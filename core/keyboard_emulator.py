import time
import threading
import ctypes
import ctypes.wintypes
from enum import Enum
from typing import Optional, Callable, List


_ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


# 与 window_capture.py 保持一致：显式声明 Win32 函数原型，64 位下才能正确处理
# 参数；否则 VkKeyScanW / SendInput 等按默认 c_int 转换会出问题。
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.VkKeyScanW.argtypes = [ctypes.wintypes.WCHAR]
_user32.VkKeyScanW.restype = ctypes.c_short
_user32.keybd_event.argtypes = [
    ctypes.wintypes.BYTE, ctypes.wintypes.BYTE,
    ctypes.wintypes.DWORD, _ULONG_PTR,
]
_user32.keybd_event.restype = None


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.wintypes.DWORD),
        ("wParamL", ctypes.wintypes.WORD),
        ("wParamH", ctypes.wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.wintypes.DWORD), ("u", _INPUTUNION)]


# SendInput 的原型引用了上面的 _INPUT 结构，必须在结构定义之后声明。
_user32.SendInput.argtypes = [
    ctypes.wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int,
]
_user32.SendInput.restype = ctypes.wintypes.UINT


def send_unicode_char(ch):
    """通过 SendInput 输入任意 Unicode 字符（中文、符号等）。"""
    code = ord(ch)
    if code > 0xFFFF:
        code -= 0x10000
        codes = [0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)]
    else:
        codes = [code]

    events = []
    for scan in codes:
        events.append((0, scan, 0x0004))
        events.append((0, scan, 0x0004 | 0x0002))

    inputs = (_INPUT * len(events))()
    for index, (vk, scan, flags) in enumerate(events):
        inputs[index].type = 1
        inputs[index].ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    sent = _user32.SendInput(
        len(events), inputs, ctypes.sizeof(_INPUT)
    )
    return sent == len(events)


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
        self._run_sequence = None
        self._repeat = 1
        self._interval_ms = 100
        self._on_state_change: Optional[Callable] = None
        self._on_log: Optional[Callable] = None
        self._pressed_keys = set()
        self._held_down = set()   # 由序列里的 down 动作显式按住的键（暂停后需要恢复）
        # 为打出 ! @ # 等符号而临时按下的 Shift。暂停时它会被 _release_pressed
        # 松开，但不在 _held_down 里，恢复时必须单独补按，否则暂停在
        # “按下 Shift”和“按下主键”之间时会打出未加 Shift 的字符。
        self._transient_shift = False
        self._completed_repeats = 0
        self._run_id = 0
        self._error_count = 0
        self._warned = set()

    def _warn_once(self, key, message):
        if key in self._warned:
            return
        self._warned.add(key)
        self._log(message)

    @property
    def error_count(self):
        return self._error_count

    @property
    def state(self):
        return self._state

    @property
    def key_count(self):
        return self._key_count

    @property
    def repeat_count(self):
        return self._completed_repeats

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

    def configure(self, sequence=None, repeat=1, interval_ms=100, transient=False):
        if sequence is not None:
            if transient:
                self._run_sequence = list(sequence)
            else:
                self._sequence = list(sequence)
                self._run_sequence = None
        self._repeat = max(1, repeat)
        self._interval_ms = max(10, interval_ms)

    def active_sequence(self):
        if self._run_sequence is not None:
            return self._run_sequence
        return self._sequence

    def add_key(self, key: str, action: str = "press", duration_ms: int = 50):
        self._run_sequence = None
        raw = str(key)
        key = raw.lower()
        # 多字符但不是已知键名（如用户输入 "abc"）时按文本逐字输入，
        # 否则会被当成一个不存在的虚拟键而静默丢弃。
        if action == "press" and len(key) > 1 and key not in self.KEY_MAP:
            self._sequence.extend(self.make_text_sequence(raw, duration_ms))
            return
        # 中文/符号等无法直接用虚拟键表示的单个字符，走 Unicode 文本输入
        if (
            action == "press"
            and len(key) == 1
            and ord(key) > 32
            and (not key.isascii() or not key.isalnum())
        ):
            # 需要 Shift 才能打出的 ASCII 符号（! @ # 等）必须用虚拟键，
            # Unicode 直输在部分游戏 / 老程序里无效。
            char = raw.lower()
            vk = _user32.VkKeyScanW(ctypes.c_wchar(char))
            needs_shift = vk not in (-1, 0xFFFF) and bool((vk >> 8) & 0x01)
            if not (key.isascii() and needs_shift):
                self._sequence.append(
                    {"key": key, "action": "text", "duration": duration_ms}
                )
                return
        self._sequence.append(
            {"key": key, "action": action, "duration": duration_ms, "raw": raw}
        )

    def add_text(self, text: str, interval_ms: int = 50):
        self._run_sequence = None
        self._sequence.extend(self.make_text_sequence(text, interval_ms))

    def add_combo(self, keys, duration_ms: int = 50):
        """添加组合键，例如 ctrl+c，按下修饰键后再按主键，最后逆序松开。"""
        self._run_sequence = None
        keys = [str(k).strip().lower() for k in keys if str(k).strip()]
        if not keys:
            return
        for key in keys[:-1]:
            self._sequence.append({"key": key, "action": "down", "duration": duration_ms})
        self._sequence.append({"key": keys[-1], "action": "press", "duration": duration_ms})
        for key in reversed(keys[:-1]):
            self._sequence.append({"key": key, "action": "up", "duration": duration_ms})

    def clear_sequence(self):
        self._sequence.clear()
        self._run_sequence = None

    _SHIFT_VK = 0x10

    def _get_vk(self, key: str):
        """把键名转换成 (虚拟键码, 是否需要 Shift)。

        ``VkKeyScanW`` 的高字节表示修饰键状态：bit0 = Shift。
        旧实现把它直接丢掉，导致 "!"、"@"、"#"、"?" 这类符号
        最终打出来的是 "1"、"2"、"3"、"/"。
        """
        if key in self.KEY_MAP:
            return self.KEY_MAP[key], False
        if len(key) == 1:
            vk = _user32.VkKeyScanW(ctypes.c_wchar(key))
            if vk not in (-1, 0xFFFF):
                return vk & 0xFF, bool((vk >> 8) & 0x01)
            if key.isascii() and key.isalnum():
                return ord(key.upper()), False
        return None, False

    def _key_is_shift(self, key: str) -> bool:
        raw = str(key).lower()
        return raw in ("shift", "lshift", "rshift")

    def _press_key(self, vk):
        user32 = _user32
        user32.keybd_event(vk, 0, 0, 0)
        self._pressed_keys.add(vk)

    def _release_key(self, vk):
        user32 = _user32
        user32.keybd_event(vk, 0, 0x0002, 0)
        self._pressed_keys.discard(vk)

    def _release_pressed(self):
        for vk in list(self._pressed_keys):
            self._release_key(vk)

    def _send_unicode_char(self, ch):
        return send_unicode_char(ch)

    @staticmethod
    def make_text_sequence(text, interval_ms=50):
        sequence = []
        for ch in text:
            if ch in ("\r", "\n"):
                sequence.append({"key": "enter", "action": "press", "duration": interval_ms})
            elif ch == "\t":
                sequence.append({"key": "tab", "action": "press", "duration": interval_ms})
            else:
                sequence.append({"key": ch, "action": "text", "duration": interval_ms})
        return sequence

    def start(self):
        if self._state == KeyboardState.RUNNING:
            return
        if self._state == KeyboardState.PAUSED:
            # 与 resume() 保持一致：先恢复暂停时松开的组合键，再继续。
            self.resume()
            return

        if not self.active_sequence():
            self._log("按键序列为空")
            return

        self._key_count = 0
        self._completed_repeats = 0
        self._error_count = 0
        self._held_down.clear()
        self._transient_shift = False
        self._run_id += 1
        run_id = self._run_id
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = KeyboardState.RUNNING
        self._notify_state()
        self._log(f"键盘模拟开始 | 序列: {len(self.active_sequence())} 个按键 | 重复: {self._repeat} 次")
        self._thread = threading.Thread(target=self._run, args=(run_id,), daemon=True)
        self._thread.start()

    def stop(self):
        if self._state == KeyboardState.IDLE:
            return
        self._stop_event.set()
        self._pause_event.clear()
        # 递增 run_id，让工作线程的 finally 跳过收尾：否则主线程已经做过
        # 释放 + 状态通知，线程又重复一遍，还会把"被中止"谎报成"完成"。
        self._run_id += 1
        # 与连点器相同：先等工作线程退出再松键，避免它恰好在线程停止后
        # 才完成一次 keybd_event 按下，导致按键卡住。
        thread = self._thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            for _ in range(10):
                thread.join(0.1)
                if not thread.is_alive():
                    break
        self._release_pressed()
        self._held_down.clear()
        self._transient_shift = False
        self._state = KeyboardState.IDLE
        self._notify_state()

    def pause(self):
        if self._state != KeyboardState.RUNNING:
            return
        self._pause_event.set()
        # 只做物理松开，_held_down 记录逻辑上仍按住的键，继续时恢复
        self._release_pressed()
        self._state = KeyboardState.PAUSED
        self._notify_state()

    def resume(self):
        if self._state != KeyboardState.PAUSED:
            return
        # 先恢复暂停时松开的组合键（如 ctrl），再让工作线程继续，
        # 否则“继续”后的第一个组合键会缺少修饰键。
        for vk in list(self._held_down):
            self._press_key(vk)
        if self._transient_shift and self._SHIFT_VK not in self._pressed_keys:
            self._press_key(self._SHIFT_VK)
        self._pause_event.clear()
        self._state = KeyboardState.RUNNING
        self._notify_state()

    def _run(self, run_id=None):
        def stopped():
            return self._stop_event.is_set() or (
                run_id is not None and run_id != self._run_id
            )

        failed = False
        completed = False
        try:
            sequence = list(self.active_sequence())
            for rep in range(self._repeat):
                if stopped():
                    break
                for item in sequence:
                    if stopped():
                        break
                    while self._pause_event.is_set() and not stopped():
                        time.sleep(0.05)
                    if stopped():
                        break

                    action = item.get("action", "press")
                    duration = max(1, int(item.get("duration", 50))) / 1000.0

                    if action == "text":
                        if not self._send_unicode_char(item.get("key", "")):
                            self._error_count += 1
                            self._warn_once(
                                "text",
                                "部分字符发送失败，目标窗口可能以管理员权限运行",
                            )
                        self._key_count += 1
                        # 用可中断等待，stop() 时线程能立刻醒来而不是睡满 duration
                        self._stop_event.wait(duration)
                        continue

                    key = item.get("key", "")
                    vk, needs_shift = self._get_vk(key)
                    if vk is None:
                        self._error_count += 1
                        self._warn_once(
                            f"vk:{key}",
                            f"无法识别的按键已跳过: {key}",
                        )
                        continue

                    # 需要 Shift 的符号（! @ # ? 等）在按下/抬起时临时按下 Shift，
                    # 但组合键里已经按住 Shift 时不要重复按，否则抬走后会破坏组合键
                    shift = (
                        needs_shift
                        and self._SHIFT_VK not in self._pressed_keys
                        and not self._key_is_shift(key)
                    )

                    if action == "down":
                        if shift:
                            self._press_key(self._SHIFT_VK)
                            self._transient_shift = True
                        self._press_key(vk)
                        self._held_down.add(vk)
                    elif action == "up":
                        self._release_key(vk)
                        self._held_down.discard(vk)
                        if shift:
                            self._release_key(self._SHIFT_VK)
                            self._transient_shift = False
                    elif action == "press":
                        if shift:
                            self._press_key(self._SHIFT_VK)
                            self._transient_shift = True
                        self._press_key(vk)
                        self._stop_event.wait(duration)
                        self._release_key(vk)
                        if shift:
                            self._release_key(self._SHIFT_VK)
                            self._transient_shift = False

                    self._key_count += 1
                    # 按键自身的持续时间不应与间隔叠加：间隔是两次按键之间的
                    # 等待时间，press 已经睡满 duration 时只补足剩下的部分
                    wait = self._interval_ms / 1000.0
                    if action == "press":
                        wait = max(0.0, wait - duration)
                    if wait > 0:
                        self._stop_event.wait(wait)

                if stopped():
                    break
                self._completed_repeats += 1
                if rep < self._repeat - 1:
                    self._stop_event.wait(0.1)
            completed = not stopped()
        except Exception as exc:
            failed = True
            import logging
            logging.error(f"键盘模拟异常: {exc}")
            self._log(f"键盘模拟异常: {exc}")
        finally:
            # 释放物理按键必须无条件做：stop() 会递增 run_id 让下面的收尾跳过，
            # 但 join 超时时工作线程可能在 stop() 释放之后才完成一次按下，
            # 把释放一并跳过会让某个键永久卡住。_release_pressed() 是幂等的
            # （按 _pressed_keys 集合操作），最多给新任务多发一次无副作用的 keyup。
            self._release_pressed()
            if run_id is None or run_id == self._run_id:
                self._held_down.clear()
                self._state = KeyboardState.IDLE
                self._notify_state()
                stats = f"共 {self._key_count} 次按键 | 循环 {self._completed_repeats} 次"
                if failed:
                    self._log(f"键盘模拟异常终止 | {stats}")
                elif not completed:
                    self._log(f"键盘模拟已停止 | {stats}")
                else:
                    self._log(f"键盘模拟完成 | {stats}")
