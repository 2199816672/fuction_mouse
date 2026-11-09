import time
import threading
import random
import ctypes
import ctypes.wintypes
from enum import Enum
from typing import Optional, Callable, Tuple


# 与 window_capture.py 保持一致：显式声明 Win32 函数原型，64 位下才能正确处理
# 句柄 / 坐标参数（裸用 ctypes.windll.user32 时默认按 c_int 转换，存在截断风险）。
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetCursorPos.argtypes = [ctypes.POINTER(ctypes.wintypes.POINT)]
_user32.GetCursorPos.restype = ctypes.wintypes.BOOL
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = ctypes.wintypes.BOOL
_user32.mouse_event.argtypes = [
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD, ctypes.c_size_t,
]
_user32.mouse_event.restype = None


class ClickState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


class MouseClicker:
    def __init__(self):
        self._state = ClickState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._click_count = 0
        self._total_clicks = 0
        self._interval_ms = 100
        self._random_offset_ms = 0
        self._button = "left"
        self._click_mode = "single"       # single / double / hold
        self._pos_mode = "current"        # current / fixed
        self._fixed_pos: Tuple[int, int] = (0, 0)
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._on_count_change: Optional[Callable[[int], None]] = None
        self._on_state_change: Optional[Callable[[ClickState], None]] = None
        self._hold_active = False
        self._hold_button = ""
        self._hold_clicked_at = 0.0
        self._hold_owner = None
        # 保护 hold 状态：stop() 与工作线程可能同时读改写 _hold_active。
        self._hold_lock = threading.Lock()
        self._run_token = 0

    @property
    def state(self):
        return self._state

    @property
    def click_count(self):
        return self._click_count

    def set_callbacks(self, on_count=None, on_state=None):
        self._on_count_change = on_count
        self._on_state_change = on_state

    def _notify(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    def _notify_count(self):
        if self._on_count_change:
            self._on_count_change(self._click_count)

    def configure(self, interval_ms=100, total_clicks=0, random_offset_ms=0,
                  button="left", click_mode="single", pos_mode="current",
                  fixed_pos=(0, 0)):
        try:
            interval = int(interval_ms)
        except (TypeError, ValueError):
            interval = 100
        self._interval_ms = max(1, interval)
        try:
            self._total_clicks = max(0, int(total_clicks))
        except (TypeError, ValueError):
            self._total_clicks = 0
        try:
            jitter = max(0, int(random_offset_ms))
        except (TypeError, ValueError):
            jitter = 0
        # 抖动不能超过间隔的一半，否则会与下一个周期重叠
        self._random_offset_ms = min(jitter, self._interval_ms // 2)
        # 非法值回退到默认，避免 _do_click 里抛 KeyError 让连点静默中止
        self._button = button if button in self._BUTTON_FLAGS else "left"
        self._click_mode = (
            click_mode if click_mode in ("single", "double", "hold") else "single"
        )
        self._pos_mode = pos_mode if pos_mode in ("current", "fixed") else "current"
        try:
            self._fixed_pos = (int(fixed_pos[0]), int(fixed_pos[1]))
        except (TypeError, ValueError, IndexError):
            self._fixed_pos = (0, 0)

    @staticmethod
    def get_cursor_pos():
        pt = ctypes.wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    @staticmethod
    def move_cursor(x, y):
        """把光标移动到屏幕坐标 (x, y)，超界时由系统自动夹紧。"""
        return bool(_user32.SetCursorPos(int(x), int(y)))

    _BUTTON_FLAGS = {
        "left":   (0x0002, 0x0004),
        "right":  (0x0008, 0x0010),
        "middle": (0x0020, 0x0040),
    }

    def _prepare_position(self, x, y):
        """固定位置模式下把光标移到目标点，返回实际使用的坐标。

        用户的鼠标可能停在任何地方，固定位置点击必须先把光标移过去，
        否则点击会落到光标当前所在的位置（之前就是这个 bug）。
        """
        if self._pos_mode == "fixed":
            try:
                _user32.SetCursorPos(int(x), int(y))
            except Exception:
                pass
            return int(x), int(y)
        return MouseClicker.get_cursor_pos()

    def _do_click_single(self, x, y):
        user32 = _user32
        flags, extra = self._BUTTON_FLAGS[self._button]
        user32.mouse_event(flags, 0, 0, 0, 0)
        user32.mouse_event(extra, 0, 0, 0, 0)

    def _do_click_double(self, x, y):
        user32 = _user32
        flags, extra = self._BUTTON_FLAGS[self._button]
        # 双击成对发出，中途不再移动光标，避免两次点击落在不同位置
        for _ in range(2):
            user32.mouse_event(flags, 0, 0, 0, 0)
            user32.mouse_event(extra, 0, 0, 0, 0)
            time.sleep(0.03)

    def _do_click_down(self, x, y):
        user32 = _user32
        flag = self._BUTTON_FLAGS[self._button][0]
        user32.mouse_event(flag, 0, 0, 0, 0)
        # 记录实际按下的键，抬起时即使配置已变也能松开正确的键
        self._hold_button = self._button

    def _do_click_up(self):
        user32 = _user32
        button = self._hold_button or self._button
        flag = self._BUTTON_FLAGS.get(button, self._BUTTON_FLAGS["left"])[1]
        user32.mouse_event(flag, 0, 0, 0, 0)

    def _do_click(self, token=None):
        if self._pos_mode == "fixed":
            x, y = self._fixed_pos
        else:
            x, y = self.get_cursor_pos()
        # 固定位置先移动光标，当前模式保持不动
        x, y = self._prepare_position(x, y)

        if self._click_mode == "double":
            self._do_click_double(x, y)
        elif self._click_mode == "hold":
            now = time.time()
            counted = False
            with self._hold_lock:
                if not self._hold_active:
                    self._do_click_down(x, y)
                    self._hold_active = True
                    # 记下是哪一轮任务按下的：旧线程退出时只能松开自己的键，
                    # 不能误松刚启动的新任务按下的键。
                    self._hold_owner = token
                    self._hold_clicked_at = now
                    self._click_count += 1
                    counted = True
                elif now - self._hold_clicked_at >= 0.5:
                    # 按住期间按 0.5 秒节流统计，否则一次长按只算一次点击
                    self._hold_clicked_at = now
                    self._click_count += 1
                    counted = True
            if counted:
                self._notify_count()
            return
        else:
            self._do_click_single(x, y)

        self._click_count += 1
        self._notify_count()

    _ANY_OWNER = object()

    def _release_hold(self, owner=_ANY_OWNER):
        """抬起按住的鼠标键。

        ``owner`` 传本轮 run token 时只释放该轮按下的键；不传（stop / pause /
        start 从主线程调用）则释放当前任意按住的键。这样即使 join 超时，
        旧线程迟到按下也能在自己的 finally 里被抬起，又不会误松新任务的键。
        """
        with self._hold_lock:
            if not self._hold_active:
                return False
            if owner is not self._ANY_OWNER and self._hold_owner != owner:
                return False
            self._do_click_up()
            self._hold_active = False
            self._hold_button = ""
            self._hold_owner = None
            return True

    def start(self):
        if self._state == ClickState.RUNNING:
            return
        if self._state == ClickState.PAUSED:
            self._pause_event.clear()
            self._state = ClickState.RUNNING
            self._notify()
            return

        self._click_count = 0
        # 上一轮若停在“按下”之后（例如异常退出），先补发抬起，避免带病开始新任务
        self._release_hold()
        self._hold_active = False
        self._stop_event.clear()
        self._pause_event.clear()
        self._run_token += 1
        token = self._run_token
        self._state = ClickState.RUNNING
        self._notify()
        self._thread = threading.Thread(target=self._run, args=(token,), daemon=True)
        self._thread.start()

    def stop(self):
        if self._state == ClickState.IDLE:
            return
        # 先让工作线程退出，再补发抬起。
        # 之前是“先抬起、后递增 token”：如果线程正好在两者之间执行到
        # hold 模式的 _do_click_down，抬起会在按下之前发生，而线程的
        # finally 又因为 token 已变而跳过释放，鼠标键就会一直卡在按下状态。
        self._stop_event.set()
        self._pause_event.clear()
        self._run_token += 1
        thread = self._thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            # 分片 join（总上限 1 秒）：等待期间线程能用 stop_event 立刻醒来，
            # 绝大多数情况会在 100ms 内退出，不会留下"按下未抬起"的窗口。
            for _ in range(10):
                thread.join(0.1)
                if not thread.is_alive():
                    break
        # 主线程无条件兜底一次；join 超时也不影响，工作线程会在自己的
        # finally 里用 token 释放迟到的按下。
        self._release_hold()
        self._state = ClickState.IDLE
        self._notify()

    def pause(self):
        if self._state != ClickState.RUNNING:
            return
        self._release_hold()
        self._pause_event.set()
        self._state = ClickState.PAUSED
        self._notify()

    def resume(self):
        if self._state != ClickState.PAUSED:
            return
        self._pause_event.clear()
        self._state = ClickState.RUNNING
        self._notify()

    def _run(self, token=None):
        def stopped():
            return self._stop_event.is_set() or (
                token is not None and token != self._run_token
            )

        try:
            self._stop_event.wait(0.3)
            while not stopped():
                if self._pause_event.is_set():
                    # 暂停/停止可能与按下动作并发，这里补一次抬起，避免按键卡住
                    self._release_hold(token)
                    time.sleep(0.05)
                    continue
                self._do_click(token)
                if stopped():
                    break
                if self._total_clicks > 0 and self._click_count >= self._total_clicks:
                    self._release_hold(token)
                    self._state = ClickState.IDLE
                    self._notify()
                    break
                base = self._interval_ms / 1000.0
                if self._random_offset_ms > 0:
                    offset = random.uniform(-self._random_offset_ms, self._random_offset_ms) / 1000.0
                    delay = max(0.001, base + offset)
                else:
                    delay = base
                self._stop_event.wait(timeout=delay)
        except Exception as e:
            import logging
            logging.error(f"连点器异常: {e}")
            self._release_hold(token)
            if token is None or token == self._run_token:
                self._state = ClickState.IDLE
                self._notify()
        finally:
            # 无条件释放"本线程自己按下"的键：stop() 递增 token 后旧线程
            # 仍可能迟到按下，若用 token 相等判断跳过，鼠标键会永久卡住。
            # _release_hold 内部按 owner 比对，不会误松新任务按下的键。
            self._release_hold(token)
