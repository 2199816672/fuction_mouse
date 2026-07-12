import time
import threading
import ctypes
import os
from enum import Enum
from pathlib import Path
from typing import Optional, Callable, List, Tuple


class MatchState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


class ImageMatcher:
    def __init__(self):
        self._state = MatchState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._match_count = 0
        self._templates: List[str] = []
        self._match_threshold = 0.8
        self._check_interval_ms = 500
        self._click_offset = (0, 0)
        self._on_match: Optional[Callable[[str, Tuple[int, int]], None]] = None
        self._on_state_change: Optional[Callable[[MatchState], None]] = None
        self._on_log: Optional[Callable[[str], None]] = None

    @property
    def state(self):
        return self._state

    @property
    def match_count(self):
        return self._match_count

    def set_callbacks(self, on_match=None, on_state=None, on_log=None):
        self._on_match = on_match
        self._on_state_change = on_state
        self._on_log = on_log

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)

    def _notify_state(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    def configure(self, templates=None, threshold=0.8, interval_ms=500, offset=(0, 0)):
        self._templates = templates or []
        self._match_threshold = threshold
        self._check_interval_ms = max(100, interval_ms)
        self._click_offset = offset

    def load_templates(self, folder: str):
        self._templates = []
        p = Path(folder)
        if p.exists():
            for f in p.glob("*.png"):
                self._templates.append(str(f))
            for f in p.glob("*.jpg"):
                self._templates.append(str(f))
        self._log(f"加载模板: {len(self._templates)} 个")

    def _capture_screen(self):
        try:
            import numpy as np
            from PIL import ImageGrab
            screenshot = ImageGrab.grab()
            return np.array(screenshot)
        except Exception as e:
            self._log(f"截图失败: {e}")
            return None

    def _match_template(self, screen, template_path):
        try:
            import cv2
            import numpy as np
            template = cv2.imread(template_path, cv2.IMREAD_COLOR)
            if template is None:
                return None
            result = cv2.matchTemplate(screen, template, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if max_val >= self._match_threshold:
                h, w = template.shape[:2]
                center = (max_loc[0] + w // 2, max_loc[1] + h // 2)
                return (center, max_val)
        except Exception:
            pass
        return None

    def _click_at(self, x, y):
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)

    def start(self):
        if self._state == MatchState.RUNNING:
            return
        if self._state == MatchState.PAUSED:
            self._pause_event.clear()
            self._state = MatchState.RUNNING
            self._notify_state()
            return

        if not self._templates:
            self._log("未加载模板图片")
            return

        self._match_count = 0
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = MatchState.RUNNING
        self._notify_state()
        self._log(f"识图点击开始 | 模板: {len(self._templates)} | 阈值: {self._match_threshold}")
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._state == MatchState.IDLE:
            return
        self._stop_event.set()
        self._pause_event.clear()
        self._state = MatchState.IDLE
        self._notify_state()

    def pause(self):
        if self._state != MatchState.RUNNING:
            return
        self._pause_event.set()
        self._state = MatchState.PAUSED
        self._notify_state()

    def resume(self):
        if self._state != MatchState.PAUSED:
            return
        self._pause_event.clear()
        self._state = MatchState.RUNNING
        self._notify_state()

    def _run(self):
        self._log("识图循环启动...")
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                time.sleep(0.05)
                continue

            screen = self._capture_screen()
            if screen is not None:
                for tpl in self._templates:
                    if self._stop_event.is_set():
                        break
                    result = self._match_template(screen, tpl)
                    if result:
                        pos, conf = result
                        cx = pos[0] + self._click_offset[0]
                        cy = pos[1] + self._click_offset[1]
                        self._log(f"匹配成功: {Path(tpl).name} | 位置: ({cx},{cy}) | 置信度: {conf:.3f}")
                        self._click_at(cx, cy)
                        self._match_count += 1
                        if self._on_match:
                            self._on_match(tpl, (cx, cy))
                        break

            self._stop_event.wait(timeout=self._check_interval_ms / 1000.0)

        self._log(f"识图结束 | 共匹配 {self._match_count} 次")
