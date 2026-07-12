import time
import threading
import random
from enum import Enum
from typing import Optional, Callable
from pynput.mouse import Button, Controller as MouseController


class ClickState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


class ClickType(Enum):
    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


BUTTON_MAP = {
    ClickType.LEFT: Button.left,
    ClickType.RIGHT: Button.right,
    ClickType.MIDDLE: Button.middle,
}


class MouseClicker:
    def __init__(self):
        self._mouse = MouseController()
        self._state = ClickState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._click_count = 0
        self._total_clicks = 0
        self._interval_ms = 100
        self._random_offset_ms = 0
        self._click_type = ClickType.LEFT
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._on_count_change: Optional[Callable[[int], None]] = None
        self._on_state_change: Optional[Callable[[ClickState], None]] = None

    @property
    def state(self) -> ClickState:
        return self._state

    @property
    def click_count(self) -> int:
        return self._click_count

    def set_callbacks(self, on_count=None, on_state=None):
        self._on_count_change = on_count
        self._on_state_change = on_state

    def _notify_state(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    def _notify_count(self):
        if self._on_count_change:
            self._on_count_change(self._click_count)

    def configure(self, interval_ms=100, total_clicks=0, random_offset_ms=0, click_type="left"):
        self._interval_ms = max(1, interval_ms)
        self._total_clicks = max(0, total_clicks)
        self._random_offset_ms = max(0, min(random_offset_ms, interval_ms // 2))
        self._click_type = ClickType(click_type)

    def start(self):
        if self._state == ClickState.RUNNING:
            return
        if self._state == ClickState.PAUSED:
            self._pause_event.clear()
            self._state = ClickState.RUNNING
            self._notify_state()
            return

        self._click_count = 0
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = ClickState.RUNNING
        self._notify_state()

        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._state == ClickState.IDLE:
            return
        self._stop_event.set()
        self._pause_event.clear()
        self._state = ClickState.IDLE
        self._notify_state()

    def pause(self):
        if self._state != ClickState.RUNNING:
            return
        self._pause_event.set()
        self._state = ClickState.PAUSED
        self._notify_state()

    def resume(self):
        if self._state != ClickState.PAUSED:
            return
        self._pause_event.clear()
        self._state = ClickState.RUNNING
        self._notify_state()

    def _do_click(self):
        self._mouse.click(BUTTON_MAP.get(self._click_type, Button.left))
        self._click_count += 1
        self._notify_count()

    def _run(self):
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                time.sleep(0.05)
                continue

            self._do_click()

            if self._total_clicks > 0 and self._click_count >= self._total_clicks:
                self._state = ClickState.IDLE
                self._notify_state()
                break

            base_delay = self._interval_ms / 1000.0
            if self._random_offset_ms > 0:
                offset = random.uniform(-self._random_offset_ms, self._random_offset_ms) / 1000.0
                delay = max(0.001, base_delay + offset)
            else:
                delay = base_delay

            self._stop_event.wait(timeout=delay)
