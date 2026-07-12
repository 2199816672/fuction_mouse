import time
import threading
import ctypes
from enum import Enum
from typing import Optional, Callable, List


class KeyboardState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


class KeyboardEmulator:
    def __init__(self):
        self._state = KeyboardState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._key_count = 0
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._sequence: List[dict] = []
        self._repeat = 1
        self._interval_ms = 100
        self._on_state_change: Optional[Callable] = None
        self._on_log: Optional[Callable] = None

    @property
    def state(self):
        return self._state

    @property
    def key_count(self):
        return self._key_count

    def set_callbacks(self, on_state=None, on_log=None):
        self._on_state_change = on_state
        self._on_log = on_log

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)

    def _notify_state(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    KEY_MAP = {
        "enter": 0x0D, "return": 0x0D, "space": 0x20, "tab": 0x09,
        "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
        "escape": 0x1B, "esc": 0x1B,
        "shift": 0x10, "lshift": 0x10, "rshift": 0x10,
        "ctrl": 0x11, "lctrl": 0x11, "rctrl": 0x11,
        "alt": 0x12, "lalt": 0x12, "ralt": 0x12,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
        "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
        "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
        "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
        "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
        "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
        "printscreen": 0x2C, "insert": 0x2D,
    }

    def configure(self, sequence=None, repeat=1, interval_ms=100):
        self._sequence = sequence or []
        self._repeat = max(1, repeat)
        self._interval_ms = max(10, interval_ms)

    def add_key(self, key: str, action: str = "press", duration_ms: int = 50):
        self._sequence.append({"key": key.lower(), "action": action, "duration": duration_ms})

    def add_text(self, text: str, interval_ms: int = 50):
        for ch in text:
            self._sequence.append({"key": ch, "action": "press", "duration": interval_ms})

    def clear_sequence(self):
        self._sequence.clear()

    def _get_vk(self, key: str) -> Optional[int]:
        if key in self.KEY_MAP:
            return self.KEY_MAP[key]
        if len(key) == 1:
            return ord(key.upper())
        return None

    def _press_key(self, vk):
        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, 0, 0)

    def _release_key(self, vk):
        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, 0x0002, 0)

    def start(self):
        if self._state == KeyboardState.RUNNING:
            return
        if self._state == KeyboardState.PAUSED:
            self._pause_event.clear()
            self._state = KeyboardState.RUNNING
            self._notify_state()
            return

        if not self._sequence:
            self._log("按键序列为空")
            return

        self._key_count = 0
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = KeyboardState.RUNNING
        self._notify_state()
        self._log(f"键盘模拟开始 | 序列: {len(self._sequence)} 个按键 | 重复: {self._repeat} 次")
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._state == KeyboardState.IDLE:
            return
        self._stop_event.set()
        self._pause_event.clear()
        self._state = KeyboardState.IDLE
        self._notify_state()

    def pause(self):
        if self._state != KeyboardState.RUNNING:
            return
        self._pause_event.set()
        self._state = KeyboardState.PAUSED
        self._notify_state()

    def resume(self):
        if self._state != KeyboardState.PAUSED:
            return
        self._pause_event.clear()
        self._state = KeyboardState.RUNNING
        self._notify_state()

    def _run(self):
        for rep in range(self._repeat):
            if self._stop_event.is_set():
                break
            for item in self._sequence:
                if self._stop_event.is_set():
                    break
                while self._pause_event.is_set() and not self._stop_event.is_set():
                    time.sleep(0.05)

                vk = self._get_vk(item["key"])
                if vk is None:
                    continue

                action = item.get("action", "press")
                duration = item.get("duration", 50) / 1000.0

                if action == "down":
                    self._press_key(vk)
                elif action == "up":
                    self._release_key(vk)
                elif action == "press":
                    self._press_key(vk)
                    time.sleep(duration)
                    self._release_key(vk)

                self._key_count += 1
                time.sleep(self._interval_ms / 1000.0)

            if rep < self._repeat - 1:
                time.sleep(0.1)

        self._state = KeyboardState.IDLE
        self._notify_state()
        self._log(f"键盘模拟完成 | 共 {self._key_count} 次按键")
