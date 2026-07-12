import time
import threading
import ctypes
import json
from enum import Enum
from pathlib import Path
from typing import Optional, Callable, List, Dict
from dataclasses import dataclass, asdict


class RecordState(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PLAYING = "playing"
    PAUSED = "paused"


@dataclass
class InputEvent:
    event_type: str
    timestamp: float
    button: str = ""
    x: int = 0
    y: int = 0
    key: str = ""
    action: str = ""


class Recorder:
    def __init__(self):
        self._state = RecordState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._events: List[InputEvent] = []
        self._start_time = 0.0
        self._play_count = 0
        self._play_total = 1
        self._play_speed = 1.0
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._on_state_change: Optional[Callable] = None
        self._on_event_record: Optional[Callable] = None
        self._on_log: Optional[Callable] = None

    @property
    def state(self):
        return self._state

    @property
    def event_count(self):
        return len(self._events)

    @property
    def events(self):
        return self._events

    def set_callbacks(self, on_state=None, on_event=None, on_log=None):
        self._on_state_change = on_state
        self._on_event_record = on_event
        self._on_log = on_log

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)

    def _notify_state(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    def start_record(self):
        if self._state == RecordState.RECORDING:
            return
        self._events.clear()
        self._start_time = time.time()
        self._stop_event.clear()
        self._state = RecordState.RECORDING
        self._notify_state()
        self._log("开始录制...")
        self._thread = threading.Thread(target=self._record_run, daemon=True)
        self._thread.start()

    def stop(self):
        self.stop_record()
        self.stop_play()

    def stop_record(self):
        if self._state != RecordState.RECORDING:
            return
        self._stop_event.set()
        self._state = RecordState.IDLE
        self._notify_state()
        self._log(f"录制结束 | 共 {len(self._events)} 个事件")

    def start_play(self, total=1, speed=1.0):
        if self._state == RecordState.PLAYING:
            return
        if not self._events:
            self._log("无录制事件")
            return
        self._play_count = 0
        self._play_total = max(1, total)
        self._play_speed = max(0.1, speed)
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = RecordState.PLAYING
        self._notify_state()
        self._log(f"开始回放 | 次数: {self._play_total} | 速度: {self._play_speed}x")
        self._thread = threading.Thread(target=self._play_run, daemon=True)
        self._thread.start()

    def stop_play(self):
        if self._state not in (RecordState.PLAYING, RecordState.PAUSED):
            return
        self._stop_event.set()
        self._pause_event.clear()
        self._state = RecordState.IDLE
        self._notify_state()

    def pause(self):
        if self._state == RecordState.PLAYING:
            self._pause_event.set()
            self._state = RecordState.PAUSED
            self._notify_state()
        elif self._state == RecordState.PAUSED:
            self._pause_event.clear()
            self._state = RecordState.PLAYING
            self._notify_state()

    def clear(self):
        self._events.clear()
        self._log("录制数据已清空")

    def save(self, filepath: str):
        data = [asdict(e) for e in self._events]
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        self._log(f"已保存: {filepath}")

    def load(self, filepath: str):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._events = [InputEvent(**e) for e in data]
            self._log(f"已加载: {filepath} | {len(self._events)} 个事件")
        except Exception as e:
            self._log(f"加载失败: {e}")

    def _record_run(self):
        try:
            from pynput import mouse, keyboard

            def on_move(x, y):
                if self._stop_event.is_set():
                    return False
                t = time.time() - self._start_time
                self._events.append(InputEvent("move", t, x=x, y=y))

            def on_click(x, y, button, pressed):
                if self._stop_event.is_set():
                    return False
                t = time.time() - self._start_time
                action = "down" if pressed else "up"
                btn = "left" if button == mouse.Button.left else "right" if button == mouse.Button.right else "middle"
                self._events.append(InputEvent("click", t, button=btn, x=x, y=y, action=action))
                if self._on_event_record:
                    self._on_event_record(len(self._events))

            def on_scroll(x, y, dx, dy):
                if self._stop_event.is_set():
                    return False
                t = time.time() - self._start_time
                self._events.append(InputEvent("scroll", t, x=x, y=y, action=f"{dx},{dy}"))

            def on_press(key):
                if self._stop_event.is_set():
                    return False
                t = time.time() - self._start_time
                k = str(key) if not hasattr(key, 'char') or key.char is None else key.char
                self._events.append(InputEvent("key", t, key=k, action="down"))

            def on_release(key):
                if self._stop_event.is_set():
                    return False
                t = time.time() - self._start_time
                k = str(key) if not hasattr(key, 'char') or key.char is None else key.char
                self._events.append(InputEvent("key", t, key=k, action="up"))

            ml = mouse.Listener(on_move=on_move, on_click=on_click, on_scroll=on_scroll)
            kl = keyboard.Listener(on_press=on_press, on_release=on_release)
            ml.start()
            kl.start()

            while not self._stop_event.is_set():
                time.sleep(0.01)

            ml.stop()
            kl.stop()
        except ImportError:
            self._log("请安装 pynput: pip install pynput")
        except Exception as e:
            self._log(f"录制错误: {e}")

    def _play_run(self):
        user32 = ctypes.windll.user32
        KEY_MAP = {
            "Key.enter": 0x0D, "Key.space": 0x20, "Key.tab": 0x09,
            "Key.backspace": 0x08, "Key.delete": 0x2E, "Key.esc": 0x1B,
            "Key.shift": 0x10, "Key.shift_l": 0x10, "Key.shift_r": 0x10,
            "Key.ctrl": 0x11, "Key.ctrl_l": 0x11, "Key.ctrl_r": 0x11,
            "Key.alt": 0x12, "Key.alt_l": 0x12, "Key.alt_r": 0x12,
            "Key.up": 0x26, "Key.down": 0x28, "Key.left": 0x25, "Key.right": 0x27,
            "Key.f1": 0x70, "Key.f2": 0x71, "Key.f3": 0x72, "Key.f4": 0x73,
            "Key.f5": 0x74, "Key.f6": 0x75, "Key.f7": 0x76, "Key.f8": 0x77,
            "Key.f9": 0x78, "Key.f10": 0x79, "Key.f11": 0x7A, "Key.f12": 0x7B,
        }

        for play_idx in range(self._play_total):
            if self._stop_event.is_set():
                break
            self._log(f"回放第 {play_idx + 1}/{self._play_total} 次")
            prev_time = 0.0
            for evt in self._events:
                if self._stop_event.is_set():
                    break
                while self._pause_event.is_set() and not self._stop_event.is_set():
                    time.sleep(0.05)

                delay = (evt.timestamp - prev_time) / self._play_speed
                if delay > 0:
                    self._stop_event.wait(timeout=delay)
                prev_time = evt.timestamp

                if evt.event_type == "move":
                    user32.SetCursorPos(evt.x, evt.y)
                elif evt.event_type == "click":
                    if evt.action == "down":
                        if evt.button == "left":
                            user32.mouse_event(0x0002, 0, 0, 0, 0)
                        elif evt.button == "right":
                            user32.mouse_event(0x0008, 0, 0, 0, 0)
                    elif evt.action == "up":
                        if evt.button == "left":
                            user32.mouse_event(0x0004, 0, 0, 0, 0)
                        elif evt.button == "right":
                            user32.mouse_event(0x0010, 0, 0, 0, 0)
                elif evt.event_type == "key":
                    vk = KEY_MAP.get(evt.key, None)
                    if vk is None and len(evt.key) == 1:
                        vk = ord(evt.key.upper())
                    if vk is not None:
                        if evt.action == "down":
                            user32.keybd_event(vk, 0, 0, 0)
                        elif evt.action == "up":
                            user32.keybd_event(vk, 0, 0x0002, 0)

            self._play_count = play_idx + 1

        self._state = RecordState.IDLE
        self._notify_state()
        self._log(f"回放完成 | 共 {self._play_count} 次")
