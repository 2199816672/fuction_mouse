import time
import threading
import random
import ctypes
import ctypes.wintypes
from enum import Enum
from typing import Optional, Callable, Tuple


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
        self._interval_ms = max(1, interval_ms)
        self._total_clicks = max(0, total_clicks)
        self._random_offset_ms = max(0, min(random_offset_ms, interval_ms // 2))
        self._button = button
        self._click_mode = click_mode
        self._pos_mode = pos_mode
        self._fixed_pos = fixed_pos

    @staticmethod
    def get_cursor_pos():
        pt = ctypes.wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def _do_click_single(self, x, y):
        user32 = ctypes.windll.user32
        flags, extra = {
            "left":   (0x0002, 0x0004),
            "right":  (0x0008, 0x0010),
            "middle": (0x0020, 0x0040),
        }[self._button]
        if self._pos_mode == "fixed":
            user32.SetCursorPos(x, y)
        user32.mouse_event(flags, 0, 0, 0, 0)
        user32.mouse_event(extra, 0, 0, 0, 0)

    def _do_click_double(self, x, y):
        self._do_click_single(x, y)
        time.sleep(0.03)
        self._do_click_single(x, y)

    def _do_click_down(self, x, y):
        user32 = ctypes.windll.user32
        flag = {
            "left": 0x0002,
            "right": 0x0008,
            "middle": 0x0020,
        }[self._button]
        if self._pos_mode == "fixed":
            user32.SetCursorPos(x, y)
        user32.mouse_event(flag, 0, 0, 0, 0)

    def _do_click_up(self):
        user32 = ctypes.windll.user32
        flag = {
            "left": 0x0004,
            "right": 0x0010,
            "middle": 0x0040,
        }[self._button]
        user32.mouse_event(flag, 0, 0, 0, 0)

    def _do_click(self):
        if self._pos_mode == "fixed":
            x, y = self._fixed_pos
        else:
            x, y = self.get_cursor_pos()

        if self._click_mode == "double":
            self._do_click_double(x, y)
        elif self._click_mode == "hold":
            if not self._hold_active:
                self._do_click_down(x, y)
                self._hold_active = True
            return
        else:
            self._do_click_single(x, y)

        self._click_count += 1
        self._notify_count()

    def start(self):
        if self._state == ClickState.RUNNING:
            return
        if self._state == ClickState.PAUSED:
            self._pause_event.clear()
            self._state = ClickState.RUNNING
            self._notify()
            return

        self._click_count = 0
        self._hold_active = False
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = ClickState.RUNNING
        self._notify()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._state == ClickState.IDLE:
            return
        if self._hold_active:
            self._do_click_up()
            self._hold_active = False
        self._stop_event.set()
        self._pause_event.clear()
        self._state = ClickState.IDLE
        self._notify()

    def pause(self):
        if self._state != ClickState.RUNNING:
            return
        if self._hold_active:
            self._do_click_up()
            self._hold_active = False
        self._pause_event.set()
        self._state = ClickState.PAUSED
        self._notify()

    def resume(self):
        if self._state != ClickState.PAUSED:
            return
        self._pause_event.clear()
        self._state = ClickState.RUNNING
        self._notify()

    def _run(self):
        try:
            time.sleep(0.3)
            while not self._stop_event.is_set():
                if self._pause_event.is_set():
                    time.sleep(0.05)
                    continue
                self._do_click()
                if self._total_clicks > 0 and self._click_count >= self._total_clicks:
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
            self._state = ClickState.IDLE
            self._notify()
