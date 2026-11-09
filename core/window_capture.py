#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后台窗口捕获与消息点击（Windows）

用于在不抢占鼠标、不切换前台窗口的前提下：
- 枚举可识别的顶层窗口
- 抓取指定窗口的客户区画面（PrintWindow / 屏幕抓取）
- 通过 PostMessage 向指定窗口发送鼠标点击

坐标约定：捕获到的图像就是窗口客户区，图像坐标 = 客户区坐标。
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:  # pragma: no cover - 老系统
    dwmapi = None


# ─── Win32 结构体 ────────────────────────────────────
class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


# ─── Win32 常量 ──────────────────────────────────────
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_RBUTTONDBLCLK = 0x0206
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MBUTTONDBLCLK = 0x0209

MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002
MK_MBUTTON = 0x0010

SW_RESTORE = 9
GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040

_BUTTONS = {
    "left": (WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK, MK_LBUTTON,
             MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK, MK_RBUTTON,
              MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MBUTTONDBLCLK, MK_MBUTTON,
               MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

CAPTURE_METHODS = {
    "auto": "自动（PrintWindow 优先）",
    "printwindow": "PrintWindow（后台）",
    "screen": "屏幕抓取（需窗口可见）",
}

CLICK_METHODS = {
    "background": "后台消息点击",
    "foreground": "前台鼠标点击",
}


# ─── 函数原型（64 位下必须声明，否则句柄会被截断）─────
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ScreenToClient.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.GetWindowDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.mouse_event.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t,
]
user32.mouse_event.restype = None
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    pid: int
    exe: str
    width: int
    height: int
    minimized: bool

    @property
    def display(self) -> str:
        exe = self.exe or f"PID {self.pid}"
        flag = "（最小化）" if self.minimized else ""
        return f"{self.title}  ·  {exe}{flag}"


def _window_text(hwnd) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _exe_name(pid: int) -> str:
    if not pid:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _is_cloaked(hwnd) -> bool:
    if dwmapi is None:
        return False
    cloaked = ctypes.c_int(0)
    result = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return result == 0 and cloaked.value != 0


def _window_size(hwnd) -> Tuple[int, int]:
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0, 0
    return max(0, rect.right - rect.left), max(0, rect.bottom - rect.top)


def list_windows(exclude_pid: Optional[int] = None) -> List[WindowInfo]:
    """枚举可识别的顶层窗口（排除本程序、隐藏窗口、工具窗口）。"""
    if exclude_pid is None:
        exclude_pid = os.getpid()
    result: List[WindowInfo] = []

    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _window_text(hwnd)
        if not title:
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        if _is_cloaked(hwnd):
            return True

        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == exclude_pid:
            return True

        width, height = _window_size(hwnd)
        if width < 80 or height < 60:
            return True

        result.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=title,
                class_name=_class_name(hwnd),
                pid=int(pid.value),
                exe=_exe_name(pid.value),
                width=width,
                height=height,
                minimized=bool(user32.IsIconic(hwnd)),
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    result.sort(key=lambda item: (item.minimized, item.title.casefold()))
    return result


def is_window_valid(hwnd) -> bool:
    try:
        return bool(hwnd) and bool(user32.IsWindow(int(hwnd)))
    except Exception:
        return False


def window_title(hwnd) -> str:
    if not is_window_valid(hwnd):
        return ""
    return _window_text(int(hwnd))


def find_window(title: str = "", class_name: str = "", exclude_pid: Optional[int] = None) -> int:
    """按标题/类名查找窗口，返回 hwnd（找不到返回 0）。

    ``exclude_pid`` 透传给 list_windows；默认排除本进程，
    传 0 可查找包括本进程在内的所有窗口。
    """
    title = (title or "").strip()
    class_name = (class_name or "").strip()
    if not title and not class_name:
        return 0
    windows = list_windows(exclude_pid=exclude_pid)
    for info in windows:
        if title and info.title == title and (not class_name or info.class_name == class_name):
            return info.hwnd
    for info in windows:
        if title and title in info.title:
            return info.hwnd
    for info in windows:
        if class_name and info.class_name == class_name:
            return info.hwnd
    return 0


def client_rect_on_screen(hwnd) -> Optional[Tuple[int, int, int, int]]:
    """返回客户区在屏幕上的 (left, top, width, height)。"""
    if not is_window_valid(hwnd):
        return None
    client = RECT()
    if not user32.GetClientRect(int(hwnd), ctypes.byref(client)):
        return None
    width = client.right - client.left
    height = client.bottom - client.top
    if width <= 0 or height <= 0:
        return None
    point = POINT(0, 0)
    if not user32.ClientToScreen(int(hwnd), ctypes.byref(point)):
        return None
    return int(point.x), int(point.y), int(width), int(height)


def _is_blank(image) -> bool:
    try:
        import numpy as np
        return image is None or (float(np.mean(image)) < 1.0 and float(np.std(image)) < 1.0)
    except Exception:
        return image is None


def _to_bgr(array):
    import cv2

    if array.ndim == 3 and array.shape[2] == 4:
        return cv2.cvtColor(array, cv2.COLOR_RGBA2BGR)
    if array.ndim == 3 and array.shape[2] == 3:
        return cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
    return array


def screen_click(
    x: int,
    y: int,
    action: str = "left",
    hold_ms: int = 300,
    stop_event=None,
) -> None:
    """前台鼠标点击（会移动光标）。

    ``stop_event`` 用于长按过程中响应停止请求；无论是否中途停止，
    都会确保发送抬起消息，避免鼠标键卡在按下状态。
    """
    spec = _BUTTONS.get(action if action in _BUTTONS else "left")
    down, up = spec[4], spec[5]
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.02)
    if action == "double":
        for _ in range(2):
            user32.mouse_event(down, 0, 0, 0, 0)
            user32.mouse_event(up, 0, 0, 0, 0)
            time.sleep(0.04)
    elif action == "hold":
        try:
            user32.mouse_event(down, 0, 0, 0, 0)
            deadline = time.time() + max(0.05, hold_ms / 1000.0)
            while time.time() < deadline:
                if stop_event is not None and stop_event.is_set():
                    break
                time.sleep(min(0.02, max(0.0, deadline - time.time())))
        finally:
            user32.mouse_event(up, 0, 0, 0, 0)
    else:
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)


class WindowCapture:
    """针对单个窗口的捕获与后台点击。"""

    def __init__(self, hwnd: int, method: str = "auto"):
        self.hwnd = int(hwnd or 0)
        self.method = method if method in CAPTURE_METHODS else "auto"
        self.last_error = ""
        self.last_capture = ""

    # ─── 基本信息 ─────────────────────────────────
    @property
    def valid(self) -> bool:
        return is_window_valid(self.hwnd)

    @property
    def title(self) -> str:
        return window_title(self.hwnd)

    @property
    def minimized(self) -> bool:
        return bool(self.hwnd) and bool(user32.IsIconic(self.hwnd))

    def client_size(self) -> Tuple[int, int]:
        rect = RECT()
        if not self.hwnd or not user32.GetClientRect(self.hwnd, ctypes.byref(rect)):
            return 0, 0
        return max(0, rect.right - rect.left), max(0, rect.bottom - rect.top)

    def client_origin_on_screen(self) -> Tuple[int, int]:
        rect = client_rect_on_screen(self.hwnd)
        if rect is None:
            return 0, 0
        return rect[0], rect[1]

    def client_to_screen(self, x: int, y: int) -> Tuple[int, int]:
        point = POINT(int(x), int(y))
        if not self.hwnd or not user32.ClientToScreen(self.hwnd, ctypes.byref(point)):
            return int(x), int(y)
        return int(point.x), int(point.y)

    def bring_to_front(self) -> None:
        if not self.valid:
            return
        if user32.IsIconic(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_RESTORE)
        elif user32.GetForegroundWindow() == self.hwnd:
            # 已经是前台窗口，跳过附加线程输入：一阵无谓的焦点切换
            # 会让目标窗口短暂失去激活状态（例如输入框光标闪烁）。
            return
        current = kernel32.GetCurrentThreadId()
        foreground = user32.GetForegroundWindow()
        target = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        attached = False
        try:
            if target and target != current:
                # 必须与下面的 detach 成对出现：即使 BringWindowToTop 抛异常，
                # 也不能把两个线程的输入队列永久粘在一起（会导致界面卡死不响应点击）
                user32.AttachThreadInput(current, target, True)
                attached = True
            user32.BringWindowToTop(self.hwnd)
            user32.SetForegroundWindow(self.hwnd)
        except Exception:
            pass
        finally:
            if attached:
                try:
                    user32.AttachThreadInput(current, target, False)
                except Exception:
                    pass

    # ─── 捕获 ─────────────────────────────────────
    def capture(self):
        """返回客户区 BGR 图像；失败返回 None。"""
        if not self.valid:
            self.last_error = "窗口已关闭"
            return None

        self.last_error = ""
        if self.method in ("auto", "printwindow"):
            image = self._print_window()
            if image is not None and _is_blank(image):
                # 目标窗口刚创建 / 刚恢复时，PrintWindow 偶尔会返回一张全零位图；
                # 再试一次通常就正常了。直接判定失败会让 auto 模式无故回退到
                # 屏幕抓取，从而截到覆盖在目标窗口之上的其它窗口。
                time.sleep(0.02)
                retry = self._print_window()
                if retry is not None:
                    image = retry
            if image is not None and not _is_blank(image):
                self.last_capture = "printwindow"
                return image
            if self.method == "printwindow":
                self.last_error = "PrintWindow 返回空白画面（该窗口可能不支持后台截图）"
                return None

        if self.method in ("auto", "screen"):
            image = self._grab_screen()
            if image is not None:
                self.last_capture = "screen"
                return image
            if not self.last_error:
                self.last_error = "屏幕抓取失败（窗口可能最小化或不在可见区域）"
        return None

    def _print_window(self):
        import numpy as np

        rect = RECT()
        if not user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return None
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return None

        hdc_window = user32.GetWindowDC(self.hwnd)
        if not hdc_window:
            return None
        hdc_mem = None
        bitmap = None
        old_object = None
        try:
            hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
            bitmap = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
            if not hdc_mem or not bitmap:
                return None
            old_object = gdi32.SelectObject(hdc_mem, bitmap)

            ok = user32.PrintWindow(self.hwnd, hdc_mem, PW_RENDERFULLCONTENT)
            if not ok:
                ok = user32.PrintWindow(self.hwnd, hdc_mem, 0)
            if not ok:
                return None

            info = BITMAPINFO()
            info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            info.bmiHeader.biWidth = width
            info.bmiHeader.biHeight = -height  # 负数 = 自上而下
            info.bmiHeader.biPlanes = 1
            info.bmiHeader.biBitCount = 32
            info.bmiHeader.biCompression = 0

            buffer = ctypes.create_string_buffer(width * height * 4)
            lines = gdi32.GetDIBits(
                hdc_mem, bitmap, 0, height, buffer, ctypes.byref(info), 0
            )
            if lines == 0:
                return None

            frame = np.frombuffer(buffer, dtype=np.uint8).reshape(height, width, 4)
            frame = frame[:, :, :3]

            # 裁掉标题栏/边框，只保留客户区
            origin = POINT(0, 0)
            user32.ClientToScreen(self.hwnd, ctypes.byref(origin))
            offset_x = origin.x - rect.left
            offset_y = origin.y - rect.top
            client_w, client_h = self.client_size()
            if client_w <= 0 or client_h <= 0:
                return None
            left = max(0, min(width - 1, offset_x))
            top = max(0, min(height - 1, offset_y))
            right = min(width, left + client_w)
            bottom = min(height, top + client_h)
            if right - left < 2 or bottom - top < 2:
                return None
            return frame[top:bottom, left:right].copy()
        except Exception as exc:  # pragma: no cover - 依赖系统状态
            self.last_error = f"PrintWindow 异常: {exc}"
            return None
        finally:
            # 先把原位图选回 DC（此时新位图已不再被 DC 选中），再无条件删除
            # 新建的位图。SelectObject 失败意味着新位图根本没被选入 DC，同样
            # 必须删除，否则每轮截图泄漏一个 HBITMAP，最终 GDI 资源耗尽。
            if hdc_mem and old_object:
                gdi32.SelectObject(hdc_mem, old_object)
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if hdc_mem:
                gdi32.DeleteDC(hdc_mem)
            if hdc_window:
                user32.ReleaseDC(self.hwnd, hdc_window)

    def _grab_screen(self):
        if self.minimized:
            return None
        rect = client_rect_on_screen(self.hwnd)
        if rect is None:
            return None
        try:
            from PIL import ImageGrab
            import numpy as np

            left, top, width, height = rect
            try:
                shot = ImageGrab.grab(
                    bbox=(left, top, left + width, top + height), all_screens=True
                )
            except TypeError:
                shot = ImageGrab.grab(bbox=(left, top, left + width, top + height))
            return _to_bgr(np.array(shot))
        except Exception as exc:
            self.last_error = f"屏幕抓取异常: {exc}"
            return None

    # ─── 点击 ─────────────────────────────────────
    def _click_target(self, client_x: int, client_y: int) -> Tuple[int, int, int]:
        """找到点击位置最深的子窗口，返回 (hwnd, 该窗口的客户区 x, y)。

        某些程序（浏览器、游戏渲染器、Tk/Qt 等）把内容放在子窗口里，
        只向顶层窗口发消息不会触发交互，因此优先发给命中的子窗口。
        """
        if not self.valid:
            return 0, int(client_x), int(client_y)

        screen_x, screen_y = self.client_to_screen(client_x, client_y)
        candidates = []

        def _callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            if user32.GetAncestor(hwnd, GA_ROOT) != self.hwnd:
                return True
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if width <= 0 or height <= 0:
                return True
            if not (rect.left <= screen_x < rect.right and rect.top <= screen_y < rect.bottom):
                return True
            candidates.append((width * height, int(hwnd)))
            return True

        try:
            user32.EnumChildWindows(self.hwnd, WNDENUMPROC(_callback), 0)
        except Exception:
            candidates = []

        if not candidates:
            return self.hwnd, int(client_x), int(client_y)

        candidates.sort()
        child = candidates[0][1]
        point = POINT(int(screen_x), int(screen_y))
        if not user32.ScreenToClient(child, ctypes.byref(point)):
            return self.hwnd, int(client_x), int(client_y)
        return child, int(point.x), int(point.y)

    def post_click(
        self, x: int, y: int, action: str = "left", hold_ms: int = 300,
        stop_event=None,
    ) -> bool:
        """向窗口发送后台鼠标消息（坐标为客户区坐标）。"""
        if not self.valid or action == "none":
            return False
        client_w, client_h = self.client_size()
        if client_w <= 0 or client_h <= 0:
            return False
        target, local_x, local_y = self._click_target(x, y)
        if not target:
            return False

        target_rect = RECT()
        if user32.GetClientRect(target, ctypes.byref(target_rect)):
            target_w = target_rect.right - target_rect.left
            target_h = target_rect.bottom - target_rect.top
            # 子窗口可能命中在非客户区（边框），坐标会是负数；
            # 必须同时夹紧上下界，否则 LPARAM 里会出现越界坐标。
            local_x = max(0, min(target_w - 1, local_x)) if target_w > 0 else max(0, local_x)
            local_y = max(0, min(target_h - 1, local_y)) if target_h > 0 else max(0, local_y)

        lparam = wintypes.LPARAM(
            ((local_y & 0xFFFF) << 16) | (local_x & 0xFFFF)
        )

        spec = _BUTTONS.get(action if action in _BUTTONS else "left")
        down, up, dbl, mask = spec[0], spec[1], spec[2], spec[3]

        def _post(message, wparam, param) -> bool:
            """发送消息并返回是否成功。

            PostMessage 被目标进程拒绝（典型情况：目标以管理员权限运行，
            本程序权限不足）时会返回 0，必须如实报告失败，不能假装点击成功。
            """
            try:
                return bool(user32.PostMessageW(target, message, wparam, param))
            except Exception:
                return False

        def _post_up() -> bool:
            """抬起消息必须检查结果，否则目标窗口会一直认为按键处于按下状态。"""
            if _post(up, 0, lparam):
                return True
            self.last_error = self._post_rejected_message()
            return False

        try:
            _post(WM_MOUSEMOVE, 0, lparam)
            time.sleep(0.01)
            if action == "double":
                if not _post(down, mask, lparam):
                    self.last_error = self._post_rejected_message()
                    return False
                if not _post_up():
                    return False
                if not _post(dbl, mask, lparam):
                    self.last_error = self._post_rejected_message()
                    return False
                if not _post_up():
                    return False
            elif action == "hold":
                if not _post(down, mask, lparam):
                    self.last_error = self._post_rejected_message()
                    return False
                released = True
                try:
                    deadline = time.time() + max(0.05, hold_ms / 1000.0)
                    while time.time() < deadline:
                        if stop_event is not None and stop_event.is_set():
                            break
                        time.sleep(min(0.02, max(0.0, deadline - time.time())))
                finally:
                    # 异常/停止时也必须补发抬起消息，否则目标窗口会一直认为按键被按下
                    released = _post_up()
                # 抬起失败时不能报告成功：目标窗口可能一直处于按下状态
                if not released:
                    return False
            else:
                if not _post(down, mask, lparam):
                    self.last_error = self._post_rejected_message()
                    return False
                if not _post_up():
                    return False
                if action == "left":
                    _post(WM_MOUSEMOVE, 0, lparam)
            return True
        except Exception as exc:
            self.last_error = f"后台点击失败: {exc}"
            return _post_up() or False

    @staticmethod
    def _post_rejected_message() -> str:
        code = ctypes.get_last_error()
        suffix = f"（错误码 {code}）" if code else ""
        return (
            f"目标窗口拒绝了后台点击消息{suffix}，"
            "可能需要以管理员权限运行本程序，或改用「前台鼠标点击」"
        )
