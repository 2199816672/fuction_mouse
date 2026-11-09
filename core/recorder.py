import time
import threading
import ctypes
import ctypes.wintypes
import json
import math
import os
from enum import Enum
from typing import Optional, Callable, List
from dataclasses import dataclass, asdict


class RecordState(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PLAYING = "playing"
    PAUSED = "paused"


# 与 window_capture.py / clicker.py / keyboard_emulator.py 保持一致：显式声明
# Win32 函数原型，64 位下才能正确处理参数（裸用 ctypes.windll.user32 时默认按
# c_int 转换，写入坐标 / 虚拟键码时存在截断风险）。
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.VkKeyScanW.argtypes = [ctypes.wintypes.WCHAR]
_user32.VkKeyScanW.restype = ctypes.c_short
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = ctypes.wintypes.BOOL
_user32.mouse_event.argtypes = [
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD, ctypes.c_size_t,
]
_user32.mouse_event.restype = None
_user32.keybd_event.argtypes = [
    ctypes.wintypes.BYTE, ctypes.wintypes.BYTE,
    ctypes.wintypes.DWORD, ctypes.c_ulonglong,
]
_user32.keybd_event.restype = None


@dataclass
class InputEvent:
    event_type: str
    timestamp: float
    button: str = ""
    x: int = 0
    y: int = 0
    key: str = ""
    action: str = ""


_EVENT_TYPES = {"move", "click", "scroll", "key"}


# 连续移动中停顿超过这个时间，就认为开始了新的一次移动操作
MOVE_MERGE_GAP = 0.8


def build_operations(events):
    """把底层事件合并成用户理解的“一次操作”。

    录制时一次点击会产生 down / up 两条记录，一次按键同理；鼠标移动
    还会产生大量采样点。直接用原始条数作为“事件数量”会明显偏大，也不
    方便用户编辑。这里按操作合并：

    - 一次点击（按下 + 抬起）算 1 个事件
    - 一次按键（按下 + 抬起）算 1 个事件
    - 一次滚轮滚动算 1 个事件
    - 连续的一段鼠标移动算 1 个事件（停顿超过 MOVE_MERGE_GAP 会切开）

    返回的每个操作都带 ``indices`` 与 ``end_index``，指向原始事件列表中的
    位置，修改操作时可以直接回写到真正的录制数据。
    """
    operations = []
    open_clicks = {}
    open_keys = {}
    last_was_move = False
    last_move_time = 0.0

    for index, evt in enumerate(events):
        event_type = getattr(evt, "event_type", "")

        if event_type == "move":
            same_move = (
                last_was_move
                and operations
                and operations[-1]["kind"] == "move"
                and (evt.timestamp - last_move_time) <= MOVE_MERGE_GAP
            )
            if same_move:
                op = operations[-1]
                op["indices"].append(index)
                op["end_index"] = index
                op["timestamp"] = evt.timestamp
                op["x"], op["y"] = evt.x, evt.y
            else:
                operations.append({
                    "kind": "move",
                    "x": evt.x,
                    "y": evt.y,
                    "timestamp": evt.timestamp,
                    "start_time": evt.timestamp,
                    "indices": [index],
                    "end_index": index,
                })
            last_was_move = True
            last_move_time = evt.timestamp
            continue

        last_was_move = False

        if event_type == "click":
            action = str(getattr(evt, "action", "") or "")
            button = str(getattr(evt, "button", "") or "left")
            if action == "up":
                # 抬起要合并到对应的按下操作里，否则一次点击会显示成两条
                op = open_clicks.pop(button, None)
                if op is not None:
                    op["indices"].append(index)
                    op["end_index"] = index
                    op["timestamp"] = evt.timestamp
                    op["x"], op["y"] = evt.x, evt.y
                    continue
            op = {
                "kind": "click",
                "button": button,
                "x": evt.x,
                "y": evt.y,
                "timestamp": evt.timestamp,
                "start_time": evt.timestamp,
                "indices": [index],
                "end_index": index,
            }
            operations.append(op)
            if action != "up":
                open_clicks[button] = op

        elif event_type == "key":
            action = str(getattr(evt, "action", "") or "")
            key = str(getattr(evt, "key", "") or "")
            if action == "up":
                op = open_keys.pop(key, None)
                if op is not None:
                    op["indices"].append(index)
                    op["end_index"] = index
                    op["timestamp"] = evt.timestamp
                    continue
                operations.append({
                    "kind": "key",
                    "key": key,
                    "x": 0,
                    "y": 0,
                    "timestamp": evt.timestamp,
                    "start_time": evt.timestamp,
                    "indices": [index],
                    "end_index": index,
                })
                continue
            op = open_keys.get(key)
            if op is None:
                op = {
                    "kind": "key",
                    "key": key,
                    "x": 0,
                    "y": 0,
                    "timestamp": evt.timestamp,
                    "start_time": evt.timestamp,
                    "indices": [index],
                    "end_index": index,
                }
                operations.append(op)
                open_keys[key] = op
            else:
                # 长按或系统自动重复：并到同一个按键操作里
                op["indices"].append(index)
                op["end_index"] = index
                op["timestamp"] = evt.timestamp

        elif event_type == "scroll":
            operations.append({
                "kind": "scroll",
                "x": evt.x,
                "y": evt.y,
                "scroll": str(getattr(evt, "action", "") or ""),
                "timestamp": evt.timestamp,
                "start_time": evt.timestamp,
                "indices": [index],
                "end_index": index,
            })

    return operations


def _parse_event(raw):
    """把 JSON 里的一条记录转成 InputEvent，非法内容返回 None。

    旧版本或手工编辑的文件可能包含未知字段、错误类型或多余事件，
    这里逐条容错而不是让整个录制文件加载失败。
    """
    if not isinstance(raw, dict):
        return None
    event_type = str(raw.get("event_type") or "")
    if event_type not in _EVENT_TYPES:
        return None
    try:
        timestamp = float(raw.get("timestamp", 0.0))
        # json.load 会把 1e400 / Infinity 解析成 inf，传给 Event.wait(inf)
        # 会抛 OverflowError 让整份录像无法回放；这类记录直接丢弃。
        if not math.isfinite(timestamp):
            return None
        timestamp = max(0.0, timestamp)
    except (TypeError, ValueError, OverflowError):
        return None
    try:
        x = int(raw.get("x", 0))
        y = int(raw.get("y", 0))
    except (TypeError, ValueError, OverflowError):
        # json.load 会把 Infinity / 1e400 解析成 inf，int(inf) 抛的是
        # OverflowError；漏掉它会让整份录像加载失败，而不是只跳过这一条。
        x, y = 0, 0
    return InputEvent(
        event_type=event_type,
        timestamp=timestamp,
        button=str(raw.get("button") or ""),
        x=x,
        y=y,
        key=str(raw.get("key") or ""),
        action=str(raw.get("action") or ""),
    )



class Recorder:
    def __init__(self):
        self._state = RecordState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._events: List[InputEvent] = []
        self._start_time = 0.0
        self._play_count = 0
        self._play_total = 1
        self._play_speed = 1.0
        self._record_mode = "both"        # both / mouse / keyboard
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._on_state_change: Optional[Callable] = None
        self._on_event_record: Optional[Callable] = None
        self._on_log: Optional[Callable] = None
        # 必须在 __init__ 里初始化：未调用 set_callbacks() 就直接回放时，
        # _play_run 会在第一个事件后因属性不存在抛 AttributeError，异常被吞掉
        # 后还会错误地报告"回放完成"。
        self._on_play_event: Optional[Callable] = None
        self._held_buttons = {}
        self._held_keys = {}
        self._record_id = 0
        self._play_id = 0
        self._last_move = None
        self._revision = 0
        # 操作缓存：录制时 operation_count 会被高频调用，避免反复重建列表。
        # 缓存键必须包含事件数量：录制过程中新事件只 append，不会递增 _revision，
        # 只用 revision 做键会让数量在第一次查询后永久停在旧值（录完显示 0 个事件，
        # 并且因为“无事件”拒绝回放）。
        self._ops_cache_signature = (-1, -1)
        self._ops_cache_len = 0

    @property
    def state(self):
        return self._state

    @property
    def event_count(self):
        return len(self._events)

    @property
    def events(self):
        return self._events

    @property
    def operations(self):
        """按“一次操作”合并后的事件列表。"""
        return build_operations(self._events)

    @property
    def operation_count(self):
        signature = (self._revision, len(self._events))
        if self._ops_cache_signature != signature:
            self._ops_cache_len = len(build_operations(self._events))
            self._ops_cache_signature = signature
        return self._ops_cache_len

    @property
    def revision(self):
        """事件内容被修改时递增，便于界面判断是否需要刷新列表。"""
        return self._revision

    @property
    def play_count(self):
        return self._play_count

    @property
    def duration(self):
        if self._state == RecordState.RECORDING and self._start_time:
            return max(0.0, time.time() - self._start_time)
        if self._events:
            return max(0.0, self._events[-1].timestamp)
        return 0.0

    def set_callbacks(self, on_state=None, on_event=None, on_log=None, on_play_event=None):
        self._on_state_change = on_state
        self._on_event_record = on_event
        self._on_log = on_log
        self._on_play_event = on_play_event

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)

    def _notify_state(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    def start_record(self, mode="both", overwrite=False):
        """开始录制。内存中已有录像时必须由调用方先确认，避免静默清空。

        返回 False 表示被拒绝（已有数据且未授权覆盖），调用方应保持界面原状。
        """
        if self._state == RecordState.RECORDING:
            return True
        if self._state in (RecordState.PLAYING, RecordState.PAUSED):
            self.stop_play()
        if self._events and not overwrite:
            self._log("已有录像，开始新录制前请先确认清空（或先保存录制）")
            return False
        self._record_mode = mode if mode in ("both", "mouse", "keyboard") else "both"
        self._events.clear()
        self._revision += 1
        self._play_count = 0
        self._start_time = time.time()
        self._last_move = None
        self._record_id += 1
        record_id = self._record_id
        self._stop_event.clear()
        self._state = RecordState.RECORDING
        self._notify_state()
        self._log("开始录制...")
        self._thread = threading.Thread(
            target=self._record_run, args=(record_id,), daemon=True
        )
        self._thread.start()
        return True

    def stop(self):
        self.stop_record()
        self.stop_play()

    def stop_record(self):
        if self._state != RecordState.RECORDING:
            return
        self._stop_event.set()
        self._record_id += 1
        # 等钩子线程真正退出再允许下一次开始录制，否则快速连按会残留
        # 两套 pynput 全局监听器，事件被重复记录或吞掉。
        thread = self._thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(0.6)
        self._state = RecordState.IDLE
        self._notify_state()
        self._log(f"录制结束 | 共 {self.operation_count} 个事件")

    def start_play(self, total=1, speed=1.0):
        if self._state == RecordState.PLAYING:
            return
        if self._state == RecordState.PAUSED:
            self.pause()
            return
        if self._state == RecordState.RECORDING:
            self.stop_record()
        if not self._events:
            self._log("无录制事件")
            return
        self._play_count = 0
        self._play_total = max(0, int(total))
        self._play_speed = max(0.1, speed)
        self._play_id += 1
        play_id = self._play_id
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = RecordState.PLAYING
        self._notify_state()
        total_text = "无限" if self._play_total == 0 else self._play_total
        self._log(f"开始回放 | 次数: {total_text} | 速度: {self._play_speed}x")
        self._thread = threading.Thread(target=self._play_run, args=(play_id,), daemon=True)
        self._thread.start()

    def stop_play(self):
        if self._state not in (RecordState.PLAYING, RecordState.PAUSED):
            return
        self._stop_event.set()
        self._play_id += 1
        self._pause_event.clear()
        self._release_all()
        self._state = RecordState.IDLE
        self._notify_state()
        self._log("回放已停止")

    def _release_all(self, owner=None):
        user32 = _user32
        up_flags = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
        xbutton_data = {"x1": 1, "x2": 2}
        for button, held_by in list(self._held_buttons.items()):
            if owner is not None and held_by != owner:
                continue
            if button in xbutton_data:
                # MOUSEEVENTF_XUP，用 data 区分 XBUTTON1/XBUTTON2
                user32.mouse_event(0x0100, 0, 0, xbutton_data[button], 0)
            else:
                flag = up_flags.get(button)
                if flag:
                    user32.mouse_event(flag, 0, 0, 0, 0)
            self._held_buttons.pop(button, None)
        for vk, held_by in list(self._held_keys.items()):
            if owner is not None and held_by != owner:
                continue
            user32.keybd_event(vk, 0, 0x0002, 0)
            self._held_keys.pop(vk, None)

    def pause(self):
        if self._state == RecordState.PLAYING:
            self._pause_event.set()
            # 暂停时释放仍按下的键/鼠标，避免用户以为已暂停但按键一直卡住
            self._release_all()
            self._state = RecordState.PAUSED
            self._notify_state()
        elif self._state == RecordState.PAUSED:
            self._pause_event.clear()
            self._state = RecordState.PLAYING
            self._notify_state()

    def clear(self):
        if self._state != RecordState.IDLE:
            self._log("请先停止录制或回放后再清空")
            return False
        self._events.clear()
        self._play_count = 0
        self._revision += 1
        self._log("录制数据已清空")
        return True

    def save(self, filepath: str):
        if self._state != RecordState.IDLE:
            self._log("请先停止录制或回放后再保存")
            return False
        # 先写临时文件再原子替换：写到一半崩溃/断电不会留下损坏的 JSON，
        # 也不会把用户已有的录像直接截断。
        tmp_path = f"{filepath}.tmp"
        try:
            data = [asdict(e) for e in self._events]
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, filepath)
        except Exception as e:
            self._log(f"保存失败: {e}")
            return False
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        self._log(f"已保存: {filepath}")
        return True

    def load(self, filepath: str):
        if self._state != RecordState.IDLE:
            self._log("请先停止录制或回放后再加载")
            return False
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                raise ValueError("录制文件根节点必须是事件数组")
            events = []
            for item in data:
                event = _parse_event(item)
                if event is not None:
                    events.append(event)
            self._events = events
            self._play_count = 0
            self._revision += 1
            self._log(f"已加载: {filepath} | {self.operation_count} 个事件")
            return True
        except Exception as e:
            self._log(f"加载失败: {e}")
            return False

    def update_operation(self, operation, x=None, y=None, button=None,
                         key=None, scroll=None):
        """修改一个操作对应的原始事件，返回是否有变化。

        - 点击：把整段移动轨迹平移到目标位置，按下 / 抬起坐标同步修改，
          抬起事件在回放时必须与按下位置一致，否则会变成拖拽。
        - 滚动：修改滚动位置与滚动量
        - 移动：把这段移动轨迹整体平移到新位置，保留移动过程
        - 按键：修改键名
        """
        if not isinstance(operation, dict):
            return False
        indices = operation.get("indices") or []
        kind = operation.get("kind")
        if not indices:
            return False

        changed = False

        def shift_to(target_x, target_y):
            """把操作结尾位置对齐到目标坐标，并平移整段轨迹。"""
            nonlocal changed
            last = self._events[indices[-1]]
            dx = int(target_x) - last.x if target_x is not None else 0
            dy = int(target_y) - last.y if target_y is not None else 0
            if dx == 0 and dy == 0:
                return
            for index in indices:
                if 0 <= index < len(self._events):
                    evt = self._events[index]
                    evt.x += dx
                    evt.y += dy
            changed = True

        if kind in ("click", "scroll", "move"):
            if x is not None or y is not None:
                shift_to(x, y)

        if kind == "click" and button is not None:
            for index in indices:
                if 0 <= index < len(self._events):
                    evt = self._events[index]
                    if evt.button != button:
                        evt.button = str(button)
                        changed = True
        elif kind == "key" and key is not None:
            for index in indices:
                if 0 <= index < len(self._events):
                    evt = self._events[index]
                    if evt.key != key:
                        evt.key = str(key)
                        changed = True
        elif kind == "scroll" and scroll is not None:
            for index in indices:
                if 0 <= index < len(self._events):
                    evt = self._events[index]
                    if evt.action != scroll:
                        evt.action = str(scroll)
                        changed = True

        if changed:
            self._revision += 1
        return changed

    def add_operation(self, kind, x=0, y=0, button="left", key="", scroll="0,-1"):
        """手动插入一次操作，方便用户补充遗漏的点击 / 移动 / 按键 / 滚动。

        新操作会追加在录制末尾，时间戳顺延，保证回放时不会与上一个操作
        同时触发。
        """
        last_time = self._events[-1].timestamp if self._events else 0.0
        spacing = 1.0 if not self._events else 0.5
        timestamp = last_time + spacing
        x, y = int(x), int(y)

        if kind == "click":
            self._events.append(
                InputEvent("click", timestamp, button=button or "left",
                           x=x, y=y, action="down")
            )
            self._events.append(
                InputEvent("click", timestamp + 0.05, button=button or "left",
                           x=x, y=y, action="up")
            )
        elif kind == "key":
            if not key:
                return False
            self._events.append(
                InputEvent("key", timestamp, key=str(key), action="down")
            )
            self._events.append(
                InputEvent("key", timestamp + 0.05, key=str(key), action="up")
            )
        elif kind == "scroll":
            self._events.append(
                InputEvent("scroll", timestamp, x=x, y=y,
                           action=str(scroll or "0,-1"))
            )
        elif kind == "move":
            self._events.append(InputEvent("move", timestamp, x=x, y=y))
        else:
            return False

        self._play_count = 0
        self._revision += 1
        return True

    def remove_operation(self, operation):
        """删除一个操作对应的全部原始事件。"""
        if not isinstance(operation, dict):
            return False
        indices = sorted(set(operation.get("indices") or []), reverse=True)
        if not indices:
            return False
        for index in indices:
            if 0 <= index < len(self._events):
                del self._events[index]
        self._revision += 1
        return True

    def _should_record_move(self, x, y, t):
        """过滤高频且几乎不移动的鼠标 move 事件，避免录制文件过大。

        点击事件本身带有坐标，回放时点击前也会移动光标，因此少量丢失
        相邻 move 采样不会影响操作结果。
        """
        last = self._last_move
        if last is not None:
            last_x, last_y, last_t = last
            if (x - last_x) ** 2 + (y - last_y) ** 2 < 4 and t - last_t < 0.02:
                return False
        self._last_move = (x, y, t)
        return True

    def _record_run(self, record_id=None):
        try:
            from pynput import mouse, keyboard

            def alive():
                return record_id is None or record_id == self._record_id

            def on_move(x, y):
                if not alive() or self._stop_event.is_set():
                    return False
                if self._record_mode == "keyboard":
                    return
                t = time.time() - self._start_time
                if self._should_record_move(x, y, t):
                    self._events.append(InputEvent("move", t, x=x, y=y))

            def on_click(x, y, button, pressed):
                if not alive() or self._stop_event.is_set():
                    return False
                if self._record_mode == "keyboard":
                    return
                t = time.time() - self._start_time
                action = "down" if pressed else "up"
                # pynput 的 Button 名称：left/right/middle/x1/x2。
                # 以前把 x1/x2 也当成中键，回放时会错误地变成中键点击。
                btn = str(getattr(button, "name", button))
                if btn not in ("left", "right", "middle", "x1", "x2"):
                    return
                self._events.append(InputEvent("click", t, button=btn, x=x, y=y, action=action))
                if self._on_event_record:
                    self._on_event_record(len(self._events))

            def on_scroll(x, y, dx, dy):
                if not alive() or self._stop_event.is_set():
                    return False
                if self._record_mode == "keyboard":
                    return
                t = time.time() - self._start_time
                self._events.append(InputEvent("scroll", t, x=x, y=y, action=f"{dx},{dy}"))

            def on_press(key):
                if not alive() or self._stop_event.is_set():
                    return False
                if self._record_mode == "mouse":
                    return
                t = time.time() - self._start_time
                k = str(key) if not hasattr(key, 'char') or key.char is None else key.char
                self._events.append(InputEvent("key", t, key=k, action="down"))

            def on_release(key):
                if not alive() or self._stop_event.is_set():
                    return False
                if self._record_mode == "mouse":
                    return
                t = time.time() - self._start_time
                k = str(key) if not hasattr(key, 'char') or key.char is None else key.char
                self._events.append(InputEvent("key", t, key=k, action="up"))

            ml = mouse.Listener(on_move=on_move, on_click=on_click, on_scroll=on_scroll)
            kl = keyboard.Listener(on_press=on_press, on_release=on_release)
            try:
                # 两个钩子必须分别启动；如果第二个启动失败，第一个也必须释放，
                # 否则会留下一个一直在后台吞鼠标事件的全局钩子。
                ml.start()
                kl.start()
                # 必须同时检查 record_id：快速停止再开始时 stop_event 会被清空，
                # 旧线程如果只看事件标志会一直存活到下一次停止。
                while not self._stop_event.is_set() and alive():
                    time.sleep(0.01)
            finally:
                # 异常或停止时都必须释放全局钩子，否则会一直在后台吞输入
                for listener in (ml, kl):
                    try:
                        listener.stop()
                    except Exception:
                        pass
                    try:
                        # pynput 的 Listener 是线程，stop() 之后等一下再放手，
                        # 避免旧监听线程在下一轮录制开始后才真正退出。
                        listener.join(0.3)
                    except Exception:
                        pass
        except ImportError:
            self._log("请安装 pynput: pip install pynput")
        except Exception as e:
            self._log(f"录制错误: {e}")
        finally:
            # 钩子启动失败（例如缺少 pynput）时界面不能一直停在“录制中”。
            # 只在仍是当前录制任务时收尾，避免覆盖刚启动的新录制。
            if (record_id is None or record_id == self._record_id) and \
                    self._state == RecordState.RECORDING:
                self._state = RecordState.IDLE
                self._notify_state()
                self._log(f"录制结束 | 共 {self.operation_count} 个事件")

    def _play_run(self, play_id=None):
        from core.keyboard_emulator import send_unicode_char

        user32 = _user32
        MOUSEEVENTF = {
            "left": (0x0002, 0x0004),
            "right": (0x0008, 0x0010),
            "middle": (0x0020, 0x0040),
            "x1": (0x0080, 0x0100),
            "x2": (0x0080, 0x0100),
        }
        XBUTTON_DATA = {"x1": 1, "x2": 2}
        KEY_MAP = {
            "Key.enter": 0x0D, "Key.space": 0x20, "Key.tab": 0x09,
            "Key.backspace": 0x08, "Key.delete": 0x2E, "Key.esc": 0x1B,
            "Key.shift": 0x10, "Key.shift_l": 0x10, "Key.shift_r": 0x10,
            "Key.ctrl": 0x11, "Key.ctrl_l": 0x11, "Key.ctrl_r": 0x11,
            "Key.alt": 0x12, "Key.alt_l": 0x12, "Key.alt_r": 0x12,
            "Key.alt_gr": 0xA5,
            "Key.cmd": 0x5B, "Key.cmd_l": 0x5B, "Key.cmd_r": 0x5C,
            "Key.menu": 0x5D,
            "Key.up": 0x26, "Key.down": 0x28, "Key.left": 0x25, "Key.right": 0x27,
            "Key.home": 0x24, "Key.end": 0x23,
            "Key.page_up": 0x21, "Key.page_down": 0x22,
            "Key.insert": 0x2D, "Key.caps_lock": 0x14,
            "Key.num_lock": 0x90, "Key.scroll_lock": 0x91,
            "Key.print_screen": 0x2C, "Key.pause": 0x13,
            "Key.f1": 0x70, "Key.f2": 0x71, "Key.f3": 0x72, "Key.f4": 0x73,
            "Key.f5": 0x74, "Key.f6": 0x75, "Key.f7": 0x76, "Key.f8": 0x77,
            "Key.f9": 0x78, "Key.f10": 0x79, "Key.f11": 0x7A, "Key.f12": 0x7B,
        }

        def alive():
            return play_id is None or play_id == self._play_id

        def key_to_vk(key):
            """返回 (虚拟键码, 是否需要按 Shift)。"""
            if key in KEY_MAP:
                return KEY_MAP[key], False
            if len(key) == 1:
                vk = user32.VkKeyScanW(ctypes.c_wchar(key))
                if vk not in (-1, 0xFFFF):
                    # 高字节是修饰键状态，bit0 表示需要 Shift。
                    # 丢掉它会把手动添加的 "!" 回放成 "1"。
                    return vk & 0xFF, bool((vk >> 8) & 0x01)
                # 按住 Ctrl 时录制到的可能是控制字符（\x01-\x1a），还原为对应字母
                code = ord(key)
                if 1 <= code <= 26:
                    vk = user32.VkKeyScanW(ctypes.c_wchar(chr(code + 96)))
                    if vk not in (-1, 0xFFFF):
                        return vk & 0xFF, bool((vk >> 8) & 0x01)
            return None, False

        failed = False
        try:
            play_idx = 0
            while True:
                if self._play_total > 0 and play_idx >= self._play_total:
                    break
                if self._stop_event.is_set() or not alive():
                    break
                if self._play_total > 0:
                    self._log(f"回放第 {play_idx + 1}/{self._play_total} 次")
                else:
                    self._log(f"回放第 {play_idx + 1} 次（无限循环）")
                prev_time = 0.0
                for evt in self._events:
                    if self._stop_event.is_set() or not alive():
                        break
                    while (
                        self._pause_event.is_set()
                        and not self._stop_event.is_set()
                        and alive()
                    ):
                        time.sleep(0.05)
                    if self._stop_event.is_set() or not alive():
                        break

                    delay = (evt.timestamp - prev_time) / self._play_speed
                    if delay > 0:
                        # 上限 60 秒：损坏/手工编辑的录像里异常大的间隔不会让
                        # Event.wait 抛 OverflowError，也不会永久卡住回放。
                        self._stop_event.wait(timeout=min(delay, 60.0))
                    if self._stop_event.is_set() or not alive():
                        break
                    # 暂停可能正好发生在等待期间；恢复前不能继续执行，
                    # 否则用户点了暂停仍会立刻触发下一个事件。
                    while (
                        self._pause_event.is_set()
                        and not self._stop_event.is_set()
                        and alive()
                    ):
                        time.sleep(0.05)
                    if self._stop_event.is_set() or not alive():
                        break
                    prev_time = evt.timestamp

                    if evt.event_type == "move":
                        user32.SetCursorPos(evt.x, evt.y)
                    elif evt.event_type == "click":
                        flags = MOUSEEVENTF.get(evt.button)
                        if not flags:
                            continue
                        # 录制可能从静止状态开始，点击前没有 move 事件，必须先把光标移到记录位置
                        user32.SetCursorPos(evt.x, evt.y)
                        data = XBUTTON_DATA.get(evt.button, 0)
                        if evt.action == "down":
                            user32.mouse_event(flags[0], 0, 0, data, 0)
                            self._held_buttons[evt.button] = play_id
                        elif evt.action == "up":
                            user32.mouse_event(flags[1], 0, 0, data, 0)
                            self._held_buttons.pop(evt.button, None)
                    elif evt.event_type == "scroll":
                        try:
                            dx_text, dy_text = str(evt.action).split(",")
                            dx, dy = int(dx_text), int(dy_text)
                        except ValueError:
                            continue
                        # 滚轮消息发给光标下的窗口
                        user32.SetCursorPos(evt.x, evt.y)
                        if dy:
                            user32.mouse_event(0x0800, 0, 0, dy * 120, 0)
                        if dx:
                            user32.mouse_event(0x01000, 0, 0, dx * 120, 0)
                    elif evt.event_type == "key":
                        vk, needs_shift = key_to_vk(evt.key)
                        if vk is not None:
                            # 需要 Shift 的符号：临时按下 Shift，抬起后立即松开，
                            # 不要加进 _held_keys，否则用户手动按住的 Shift 会被误松
                            shift = needs_shift and 0x10 not in self._held_keys
                            if evt.action == "down":
                                if shift and vk != 0x10:
                                    user32.keybd_event(0x10, 0, 0, 0)
                                user32.keybd_event(vk, 0, 0, 0)
                                self._held_keys[vk] = play_id
                            elif evt.action == "up":
                                user32.keybd_event(vk, 0, 0x0002, 0)
                                self._held_keys.pop(vk, None)
                                if shift and vk != 0x10:
                                    user32.keybd_event(0x10, 0, 0x0002, 0)
                        elif evt.action == "down" and len(evt.key) == 1:
                            # 中文等无法映射为虚拟键的字符，用 Unicode 方式输入
                            send_unicode_char(evt.key)

                    # 触发播放可视化回调
                    if self._on_play_event:
                        self._on_play_event(evt)

                if self._stop_event.is_set() or not alive():
                    break
                self._play_count = play_idx + 1
                play_idx += 1
        except Exception as exc:
            failed = True
            import logging
            logging.error(f"回放异常: {exc}")
            self._log(f"回放异常: {exc}")
        finally:
            if play_id is None:
                self._release_all()
            else:
                self._release_all(play_id)
            if alive():
                self._state = RecordState.IDLE
                self._notify_state()
                # 异常被吞掉后不能谎报"完成"，否则用户以为录像正常跑完了。
                if failed:
                    self._log(f"回放异常终止 | 已完成 {self._play_count} 次")
                elif self._stop_event.is_set():
                    self._log(f"回放已停止 | 已完成 {self._play_count} 次")
                else:
                    self._log(f"回放完成 | 共 {self._play_count} 次")
