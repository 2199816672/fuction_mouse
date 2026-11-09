import os
import re
import uuid
import threading
from enum import Enum
from pathlib import Path
from typing import Optional, Callable, List, Tuple, Dict, Any

from core.window_capture import (
    CAPTURE_METHODS,
    CLICK_METHODS,
    WindowCapture,
    screen_click,
)
from core import ocr_models


class MatchState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"


TASK_TYPE_LABELS = {
    "image": "图片",
    "feature": "特征点",
    "text": "文字",
    "pixel": "像素点",
}

PIXEL_MODE_LABELS = {
    "all": "全部满足",
    "any": "任一满足",
}

# 单个采样点允许的颜色误差（RGB 各通道 ±tol），与 czn_zero_farm 默认值一致。
DEFAULT_PIXEL_TOL = 10
MAX_PIXEL_POINTS = 64

ACTION_LABELS = {
    "none": "不点击",
    "left": "左键单击",
    "double": "左键双击",
    "right": "右键单击",
    "middle": "中键单击",
    "hold": "左键长按",
}

MATCH_MODE_LABELS = {
    "standard": "标准匹配",
    "edge": "边缘匹配（抗模糊）",
    "gradient": "梯度匹配（抗模糊）",
}

TEXT_MODE_LABELS = {
    "contains": "包含文字",
    "exact": "完全匹配",
    "regex": "正则表达式",
}

DEFAULT_SCALES = "0.9, 0.95, 1.0, 1.05, 1.1"
FULL_REGION = [0.0, 0.0, 1.0, 1.0]

TASK_DEFAULTS = {
    "id": "",
    "type": "image",
    "name": "",
    "enabled": True,
    "path": "",
    "text": "",
    "match_mode": "standard",
    "threshold": 0.8,
    "min_matches": 12,
    "action": "left",
    "hold_ms": 300,
    "offset_x": 0,
    "offset_y": 0,
    "match_count": 0,
    # 高级选项
    "search_region": list(FULL_REGION),
    "scales": "1.0",
    "canny_low": 60,
    "canny_high": 160,
    "use_mask": True,
    "find_all": False,
    "max_matches": 5,
    # 像素点任务
    "points": [],
    "pixel_mode": "all",
}


def _parse_scales(value) -> List[float]:
    """解析多尺度字符串，返回去重且递增的缩放列表。"""
    if isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = re.split(r"[,，\s]+", str(value or ""))
    scales = []
    for item in items:
        if item == "":
            continue
        try:
            scale = round(float(item), 4)
        except (TypeError, ValueError):
            continue
        if 0.2 <= scale <= 3.0 and scale not in scales:
            scales.append(scale)
    if not scales:
        scales = [1.0]
    return sorted(scales)[:9]


def normalize_scales(value) -> str:
    return ", ".join(f"{scale:g}" for scale in _parse_scales(value))


def _to_bool(value) -> bool:
    """容错地把配置/JSON 里的值转成布尔值。

    旧配置或手工编辑可能把 true/false 写成字符串，直接 bool("false")
    会得到 True，导致任务明明禁用却仍在运行。
    """
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "是")
    return bool(value)


def normalize_region(value) -> List[float]:
    region = list(FULL_REGION)
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            x, y, w, h = (float(item) for item in value)
        except (TypeError, ValueError):
            return region
        # x/y 不能等于 1.0：否则宽度/高度会被压成 0，搜索区域退化成一条线。
        x = min(0.99, max(0.0, x))
        y = min(0.99, max(0.0, y))
        w = min(1.0 - x, max(0.01, w))
        h = min(1.0 - y, max(0.01, h))
        region = [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]
    return region


def normalize_pixel_points(value) -> List[dict]:
    """把像素点采样数据整理成统一结构。

    每个点保存相对坐标 rx/ry（0~1）、目标颜色 rgb（RGB 顺序）和容差 tol，
    与 czn_zero_farm 的 PixelPoint 保持一致。坐标用相对值，窗口分辨率变化
    后规则仍然有效。
    """
    points: List[dict] = []
    if not isinstance(value, (list, tuple)):
        return points
    for raw in value:
        if len(points) >= MAX_PIXEL_POINTS:
            break
        if not isinstance(raw, dict):
            continue
        try:
            rx = min(1.0, max(0.0, float(raw.get("rx"))))
            ry = min(1.0, max(0.0, float(raw.get("ry"))))
            rgb = [int(channel) for channel in (raw.get("rgb") or [])]
        except (TypeError, ValueError):
            continue
        if len(rgb) != 3:
            continue
        rgb = [min(255, max(0, channel)) for channel in rgb]
        try:
            tol = int(raw.get("tol", DEFAULT_PIXEL_TOL))
        except (TypeError, ValueError):
            tol = DEFAULT_PIXEL_TOL
        points.append(
            {
                "rx": round(rx, 4),
                "ry": round(ry, 4),
                "rgb": rgb,
                "tol": min(255, max(0, tol)),
            }
        )
    return points


def normalize_task(raw: Optional[dict]) -> dict:
    """把界面/配置里的任务整理成统一结构。"""
    raw = raw or {}
    task = {
        key: (list(value) if isinstance(value, list) else value)
        for key, value in TASK_DEFAULTS.items()
    }
    for key in task:
        if key in raw:
            task[key] = raw[key]

    task["id"] = str(task.get("id") or uuid.uuid4().hex)
    if task["type"] not in TASK_TYPE_LABELS:
        task["type"] = "image"

    try:
        task["threshold"] = min(1.0, max(0.0, float(task["threshold"])))
    except (TypeError, ValueError):
        task["threshold"] = 0.8
    try:
        task["min_matches"] = max(1, int(task["min_matches"]))
    except (TypeError, ValueError):
        task["min_matches"] = 12
    try:
        task["hold_ms"] = max(50, int(task["hold_ms"]))
    except (TypeError, ValueError):
        task["hold_ms"] = 300
    try:
        task["offset_x"] = int(task["offset_x"])
        task["offset_y"] = int(task["offset_y"])
    except (TypeError, ValueError):
        task["offset_x"] = task["offset_y"] = 0
    try:
        task["match_count"] = max(0, int(task["match_count"]))
    except (TypeError, ValueError):
        task["match_count"] = 0
    for key, default in (("canny_low", 60), ("canny_high", 160)):
        try:
            task[key] = min(255, max(0, int(task[key])))
        except (TypeError, ValueError):
            task[key] = default
    if task["canny_low"] >= task["canny_high"]:
        task["canny_low"], task["canny_high"] = 60, 160
    try:
        task["max_matches"] = min(50, max(1, int(task["max_matches"])))
    except (TypeError, ValueError):
        task["max_matches"] = 5

    task["enabled"] = _to_bool(task["enabled"])
    task["find_all"] = _to_bool(task["find_all"])
    task["use_mask"] = _to_bool(task["use_mask"])
    task["path"] = str(task.get("path") or "")
    task["text"] = str(task.get("text") or "")
    task["scales"] = normalize_scales(task.get("scales"))
    task["search_region"] = normalize_region(task.get("search_region"))
    task["points"] = normalize_pixel_points(task.get("points"))
    task["pixel_mode"] = (
        "any" if str(task.get("pixel_mode", "all")).strip().lower() == "any" else "all"
    )
    if task["type"] == "pixel":
        # 像素点坐标本身就是相对整个窗口的，搜索区域对它没有意义。
        task["search_region"] = list(FULL_REGION)

    if task["action"] not in ACTION_LABELS:
        task["action"] = "left"
    if task["type"] == "image" and task["match_mode"] not in MATCH_MODE_LABELS:
        task["match_mode"] = "standard"
    if task["type"] == "text" and task["match_mode"] not in TEXT_MODE_LABELS:
        task["match_mode"] = "contains"

    if not task["name"]:
        if task["type"] == "text":
            task["name"] = task["text"]
        elif task["type"] == "pixel":
            if task["points"]:
                task["name"] = f"像素点 {len(task['points'])}"
        elif task["path"]:
            task["name"] = Path(task["path"]).stem
    return task


def _region_box(region, shape) -> Tuple[int, int, int, int]:
    """把归一化区域转换成像素框 (x1, y1, x2, y2)。"""
    height, width = shape[:2]
    x, y, w, h = region
    x1 = max(0, min(width - 1, int(round(x * width))))
    y1 = max(0, min(height - 1, int(round(y * height))))
    x2 = max(x1 + 1, min(width, int(round((x + w) * width))))
    y2 = max(y1 + 1, min(height, int(round((y + h) * height))))
    return x1, y1, x2, y2


def _overlap(first, second) -> bool:
    """两个 (x, y, w, h) 框是否明显重叠。"""
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    ax2, ay2 = ax + aw, ay + ah
    bx2, by2 = bx + bw, by + bh
    inter_w = min(ax2, bx2) - max(ax, bx)
    inter_h = min(ay2, by2) - max(ay, by)
    if inter_w <= 0 or inter_h <= 0:
        return False
    inter = inter_w * inter_h
    smaller = min(aw * ah, bw * bh)
    return smaller > 0 and inter / smaller > 0.35


class ImageMatcher:
    """按任务列表在指定窗口内执行识别，并通过后台消息执行点击。"""

    def __init__(self):
        self._state = MatchState.IDLE
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._run_token = 0
        self._match_count = 0
        self._tasks: List[dict] = []
        self._check_interval_ms = 500
        self._loops = 0
        self._hwnd = 0
        self._capture_method = "auto"
        self._click_method = "background"
        self._ocr_model = "auto"
        self._ocr_det_path = ""
        self._ocr_rec_path = ""
        self._ocr_model_key = ("auto", "", "")
        self._capture: Optional[WindowCapture] = None
        self._on_match: Optional[Callable[[dict, Tuple[int, int]], None]] = None
        self._on_state_change: Optional[Callable[[MatchState], None]] = None
        self._on_log: Optional[Callable[[str], None]] = None
        self._on_progress: Optional[Callable[[int, int, int], None]] = None
        self._on_need_model: Optional[Callable[[str], None]] = None
        self._ocr_notified = False

        self._template_cache: Dict[tuple, Any] = {}
        self._feature_cache: Dict[tuple, Any] = {}
        self._warned_errors = set()
        self._ocr_reader = None
        self._ocr_reader_key = None
        self._ocr_backend = ""
        self._ocr_error: Optional[str] = None
        # 停止后立刻重新开始时旧线程可能仍在识别，OCR 引擎本身不是线程安全的
        self._ocr_lock = threading.Lock()

    @property
    def state(self):
        return self._state

    @property
    def match_count(self):
        return self._match_count

    @property
    def tasks(self):
        return self._tasks

    @property
    def hwnd(self):
        return self._hwnd

    def set_callbacks(
        self,
        on_match=None,
        on_state=None,
        on_log=None,
        on_progress=None,
        on_need_model=None,
    ):
        self._on_match = on_match
        self._on_state_change = on_state
        self._on_log = on_log
        self._on_progress = on_progress
        self._on_need_model = on_need_model

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)

    def _notify_state(self):
        if self._on_state_change:
            self._on_state_change(self._state)

    def _warn_once(self, key, msg):
        if key in self._warned_errors:
            return
        self._warned_errors.add(key)
        self._log(msg)

    def _notify_progress(self, completed, total, matches):
        if self._on_progress:
            self._on_progress(completed, total, matches)

    def _notify_need_model(self, msg):
        """缺模型时只提示一次，避免每个识别周期都弹窗。"""
        if self._ocr_notified:
            return
        self._ocr_notified = True
        self._log(msg)
        if self._on_need_model:
            try:
                self._on_need_model(msg)
            except Exception:
                pass

    def configure(
        self,
        tasks=None,
        interval_ms=500,
        loops=0,
        hwnd=None,
        capture_method="auto",
        click_method="background",
        ocr_model="auto",
        ocr_det_path="",
        ocr_rec_path="",
    ):
        self._tasks = [normalize_task(t) for t in (tasks or [])]
        self._check_interval_ms = max(50, int(interval_ms))
        self._loops = max(0, int(loops))
        self._click_method = (
            click_method if click_method in CLICK_METHODS else "background"
        )
        if capture_method not in CAPTURE_METHODS:
            capture_method = "auto"

        new_ocr_key = (
            str(ocr_model or "auto"),
            str(ocr_det_path or ""),
            str(ocr_rec_path or ""),
        )
        if new_ocr_key != self._ocr_model_key:
            # 只记录新选择；真正的引擎切换在 _ensure_ocr 的锁内完成，
            # 避免旧识别线程还在推理时界面被阻塞。
            self._ocr_model_key = new_ocr_key
            self._ocr_model, self._ocr_det_path, self._ocr_rec_path = new_ocr_key
        # 每次开始运行都允许重试上次初始化失败的引擎。
        self._ocr_error = None
        self._ocr_notified = False

        new_hwnd = int(hwnd or 0)
        if self._capture is None or new_hwnd != self._hwnd or capture_method != self._capture_method:
            self._hwnd = new_hwnd
            self._capture_method = capture_method
            self._capture = WindowCapture(new_hwnd, capture_method) if new_hwnd else None
        return bool(self._capture and self._capture.valid)

    # ─── 状态控制 ──────────────────────────────────
    def start(self) -> bool:
        if self._state == MatchState.RUNNING:
            return True
        if self._state == MatchState.PAUSED:
            self._pause_event.clear()
            self._state = MatchState.RUNNING
            self._notify_state()
            return True

        enabled = [t for t in self._tasks if t.get("enabled", True)]
        if not enabled:
            self._log("没有可执行的识别任务")
            return False
        if not self._capture or not self._capture.valid:
            self._log("请先选择要识别的目标窗口（窗口可能已关闭）")
            return False

        for task in self._tasks:
            task["match_count"] = 0
        self._match_count = 0
        self._warned_errors.clear()
        self._run_token += 1
        token = self._run_token
        self._stop_event.clear()
        self._pause_event.clear()
        self._state = MatchState.RUNNING
        self._notify_state()

        if self._click_method == "foreground":
            self._capture.bring_to_front()

        loop_text = "无限" if self._loops <= 0 else str(self._loops)
        self._log(
            f"识别任务开始 | 窗口: {self._capture.title or self._hwnd} | "
            f"任务: {len(enabled)} 个 | 循环: {loop_text} | "
            f"间隔: {self._check_interval_ms}ms | "
            f"点击: {CLICK_METHODS.get(self._click_method, self._click_method)}"
        )
        self._thread = threading.Thread(target=self._run, args=(token,), daemon=True)
        self._thread.start()
        return True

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

    # ─── 主循环 ────────────────────────────────────
    def _run(self, token):
        completed = 0
        try:
            self._log("识别循环启动...")
            while not self._stop_event.is_set() and token == self._run_token:
                if self._pause_event.is_set():
                    self._stop_event.wait(0.05)
                    continue
                if self._loops > 0 and completed >= self._loops:
                    break

                image = self._capture_window()
                if image is None:
                    # 目标窗口被关闭后继续循环只会不断报同样的错误，直接结束。
                    if self._capture is None or not self._capture.valid:
                        self._log("目标窗口已关闭，识别已停止")
                        break
                    if self._stop_event.wait(self._check_interval_ms / 1000.0):
                        break
                    continue

                ctx = {
                    "image": image,
                    "proc_screen": {},
                    "orb_screen": {},
                    "ocr_results": None,
                }

                for task in self._tasks:
                    if self._stop_event.is_set() or token != self._run_token:
                        break
                    if not task.get("enabled", True):
                        continue
                    if self._pause_event.is_set():
                        while (
                            self._pause_event.is_set()
                            and not self._stop_event.is_set()
                            and token == self._run_token
                        ):
                            self._stop_event.wait(0.05)
                        if self._stop_event.is_set() or token != self._run_token:
                            break

                    try:
                        matches = self._match_task(task, ctx)
                    except Exception as exc:
                        # 单个任务出错（例如图片损坏、屏幕区域异常）不能让整个识别循环退出
                        self._warn_once(
                            f"task:{task.get('id')}",
                            f"任务「{task.get('name') or task.get('id')}」执行失败: {exc}",
                        )
                        continue

                    for (px, py), confidence in matches:
                        if self._stop_event.is_set() or token != self._run_token:
                            break
                        cx = int(round(px + task.get("offset_x", 0)))
                        cy = int(round(py + task.get("offset_y", 0)))
                        action = task.get("action", "left")

                        # 动作可能被拒绝（后台点击失败 / 目标窗口已关闭）。
                        # 只有真正执行成功才计入命中，否则统计会虚高，
                        # 界面上看起来“命中了 20 次”，实际一次都没点出去。
                        performed = True
                        if action != "none":
                            performed = self._perform_action(cx, cy, task)
                        if not performed:
                            continue

                        task["match_count"] = int(task.get("match_count", 0)) + 1
                        self._match_count += 1
                        self._log(
                            f"命中 [{TASK_TYPE_LABELS.get(task['type'], task['type'])}] "
                            f"{task.get('name') or task.get('text') or Path(task.get('path', '')).name} "
                            f"| 窗口坐标: ({cx},{cy}) | 置信度: {confidence:.3f} | "
                            f"动作: {ACTION_LABELS.get(action, action)}"
                        )
                        if self._on_match:
                            self._on_match(task, (cx, cy))
                        self._notify_progress(completed, self._loops, self._match_count)

                completed += 1
                self._notify_progress(completed, self._loops, self._match_count)

                if self._loops > 0 and completed >= self._loops:
                    break
                if self._stop_event.wait(self._check_interval_ms / 1000.0):
                    break
        except Exception as e:
            if token == self._run_token:
                self._log(f"识别线程异常: {e}")
        finally:
            if token == self._run_token:
                if not self._stop_event.is_set():
                    self._state = MatchState.IDLE
                    self._notify_state()
                self._log(f"识别结束 | 循环 {completed} 轮 | 共命中 {self._match_count} 次")

    def _match_task(self, task, ctx) -> List[Tuple[Tuple[float, float], float]]:
        task_type = task.get("type")
        if task_type == "image":
            return self._match_image(task, ctx)
        if task_type == "feature":
            return self._match_feature(task, ctx)
        if task_type == "text":
            return self._match_text(task, ctx)
        if task_type == "pixel":
            return self._match_pixel(task, ctx)
        return []

    # ─── 捕获 ─────────────────────────────────────
    def _capture_window(self):
        if not self._capture:
            return None
        image = self._capture.capture()
        if image is None:
            message = self._capture.last_error or "捕获失败"
            if self._capture.minimized:
                message = "目标窗口已最小化，后台截图可能不可用"
            self._warn_once("capture:" + message, f"窗口捕获失败: {message}")
        return image

    # ─── 模板加载/预处理 ──────────────────────────
    def _load_template_source(self, task):
        """返回 (BGR 图, alpha 蒙版或 None)。"""
        import cv2
        import numpy as np

        path = task.get("path", "")
        if not path:
            return None
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None

        key = (path, mtime, "source")
        if key in self._template_cache:
            return self._template_cache[key]

        # 先用 imdecode 读取，避免 Windows 下中文/特殊字符路径导致
        # cv2.imread 按 ANSI 解码而报 can't open/read file。
        try:
            data = np.fromfile(path, dtype=np.uint8)
            image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        except Exception:
            image = None
        if image is None:
            image = cv2.imread(path, cv2.IMREAD_UNCHANGED)
        if image is None:
            return None

        mask = None
        if image.ndim == 3 and image.shape[2] == 4:
            alpha = image[:, :, 3]
            mask = np.where(alpha > 8, 255, 0).astype(np.uint8)
            image = image[:, :, :3]
        elif image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

        data = (image, mask)
        if len(self._template_cache) > 120:
            self._template_cache.clear()
        self._template_cache[key] = data
        return data

    def _preprocess(self, image, mode, canny_low=60, canny_high=160):
        import cv2

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        if mode == "standard":
            return gray

        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        if mode == "edge":
            return cv2.Canny(blurred, int(canny_low), int(canny_high))

        gx = cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
        magnitude = cv2.magnitude(gx, gy)
        return cv2.convertScaleAbs(magnitude)

    def _prepare_screen(self, ctx, mode, canny_low, canny_high):
        key = (mode, canny_low, canny_high)
        cached = ctx["proc_screen"].get(key)
        if cached is None:
            cached = self._preprocess(ctx["image"], mode, canny_low, canny_high)
            if len(ctx["proc_screen"]) > 16:
                ctx["proc_screen"].clear()
            ctx["proc_screen"][key] = cached
        return cached

    def _template_variants(self, task, mode, canny_low, canny_high):
        """按缩放列表生成预处理后的模板，返回 [(scale, proc, mask, w, h)]。"""
        import cv2

        source = self._load_template_source(task)
        if source is None:
            return None
        image, full_mask = source
        path = task.get("path", "")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0

        variants = []
        for scale in _parse_scales(task.get("scales")):
            key = (path, mtime, mode, canny_low, canny_high, scale, "variant")
            cached = self._feature_cache.get(key)
            if cached is None:
                if scale == 1.0:
                    template = image
                    mask = full_mask
                else:
                    width = max(1, int(round(image.shape[1] * scale)))
                    height = max(1, int(round(image.shape[0] * scale)))
                    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
                    template = cv2.resize(image, (width, height), interpolation=interpolation)
                    mask = None
                    if full_mask is not None:
                        mask = cv2.resize(full_mask, (width, height), interpolation=cv2.INTER_NEAREST)
                proc = self._preprocess(template, mode, canny_low, canny_high)
                cached = (proc, mask, template.shape[1], template.shape[0])
                if len(self._feature_cache) > 200:
                    self._feature_cache.clear()
                self._feature_cache[key] = cached
            variants.append((scale, *cached))
        return variants

    # ─── 区域裁剪 ─────────────────────────────────
    @staticmethod
    def _crop(image, task):
        x1, y1, x2, y2 = _region_box(task.get("search_region", FULL_REGION), image.shape)
        return image[y1:y2, x1:x2], (x1, y1)

    # ─── 像素点匹配 ────────────────────────────────
    def _match_pixel(self, task, ctx):
        """按相对坐标校验采样点的颜色，命中后返回点击位置。

        规则参考 czn_zero_farm 的 PixelChecker：
        - 坐标使用相对值，窗口分辨率变化后仍然有效；
        - 每个采样点记录 RGB 目标值和容差，逐点比较；
        - ``pixel_mode`` 为 ``all`` 时所有点都要满足，``any`` 时任一满足即可；
        - 命中后默认点击第 1 个采样点，可用任务的点击偏移微调。
        """
        image = ctx.get("image")
        points = task.get("points") or []
        if image is None:
            return []
        if not points:
            self._warn_once(
                f"pixel:{task.get('id')}",
                f"像素点任务「{task.get('name') or task.get('id')}」还没有采样点",
            )
            return []

        height, width = image.shape[:2]
        if height <= 0 or width <= 0:
            return []

        results = []
        first_point = None
        for point in points:
            try:
                rx = float(point.get("rx", 0.0))
                ry = float(point.get("ry", 0.0))
                rgb = point.get("rgb") or []
                target_r, target_g, target_b = (int(c) for c in rgb[:3])
                tolerance = int(point.get("tol", DEFAULT_PIXEL_TOL))
            except (TypeError, ValueError):
                results.append(False)
                continue

            px = min(width - 1, max(0, int(round(rx * width))))
            py = min(height - 1, max(0, int(round(ry * height))))
            if first_point is None:
                first_point = (px, py)

            pixel = image[py, px]
            if image.ndim == 2:
                b = g = r = int(pixel)
            else:
                b, g, r = int(pixel[0]), int(pixel[1]), int(pixel[2])
            results.append(
                abs(r - target_r) <= tolerance
                and abs(g - target_g) <= tolerance
                and abs(b - target_b) <= tolerance
            )

        hit = (
            all(results)
            if task.get("pixel_mode", "all") == "all"
            else any(results)
        )
        if not hit or first_point is None:
            return []

        matched = sum(1 for ok in results if ok)
        confidence = matched / len(results) if results else 0.0
        return [(first_point, confidence)]

    # ─── 图片匹配 ──────────────────────────────────
    def _match_image(self, task, ctx):
        import cv2
        import numpy as np

        mode = task.get("match_mode", "standard")
        if mode not in MATCH_MODE_LABELS:
            mode = "standard"
        canny_low = int(task.get("canny_low", 60))
        canny_high = int(task.get("canny_high", 160))
        threshold = float(task.get("threshold", 0.8))
        find_all = bool(task.get("find_all", False))
        max_matches = int(task.get("max_matches", 5))

        variants = self._template_variants(task, mode, canny_low, canny_high)
        if variants is None:
            self._warn_once(
                f"image:{task.get('id')}",
                f"无法读取图片: {task.get('path', '')}",
            )
            return []

        screen_proc, (offset_x, offset_y) = self._crop(
            self._prepare_screen(ctx, mode, canny_low, canny_high), task
        )
        if screen_proc.ndim == 3:
            screen_proc = cv2.cvtColor(screen_proc, cv2.COLOR_BGR2GRAY)
        screen_height, screen_width = screen_proc.shape[:2]

        candidates = []
        for scale, template, mask, template_w, template_h in variants:
            if template_w > screen_width or template_h > screen_height:
                continue
            if template_w < 1 or template_h < 1:
                continue
            if mode == "standard" and float(np.std(template)) < 1e-3:
                # 只跳过这一档缩放，其它缩放仍可尝试；之前直接 return 会让
                # 整个任务在所有缩放下都放弃匹配。
                self._warn_once(
                    f"flat:{task.get('id')}:{template_w}x{template_h}",
                    f"图片特征过少，跳过该缩放: {Path(task.get('path', '')).name} "
                    f"({template_w}x{template_h})",
                )
                continue

            use_mask = bool(task.get("use_mask", True)) and mask is not None
            if use_mask and cv2.countNonZero(mask) < mask.size:
                result = None
                for method in (cv2.TM_CCOEFF_NORMED, cv2.TM_CCORR_NORMED):
                    try:
                        result = cv2.matchTemplate(
                            screen_proc, template, method, mask=mask
                        )
                        break
                    except cv2.error:
                        result = None
                if result is None:
                    use_mask = False
            else:
                use_mask = False

            if not use_mask:
                result = cv2.matchTemplate(screen_proc, template, cv2.TM_CCOEFF_NORMED)

            np.nan_to_num(result, copy=False, nan=-1.0, posinf=-1.0, neginf=-1.0)
            for score, loc in self._collect(result, threshold, template_w, template_h, find_all, max_matches):
                candidates.append(
                    (score, loc[0] + offset_x, loc[1] + offset_y, template_w, template_h)
                )

        if not candidates:
            return []

        candidates.sort(key=lambda item: item[0], reverse=True)
        if find_all:
            selected = []
            for candidate in candidates:
                box = (candidate[1], candidate[2], candidate[3], candidate[4])
                if any(
                    _overlap(box, (kept[1], kept[2], kept[3], kept[4]))
                    for kept in selected
                ):
                    continue
                selected.append(candidate)
                if len(selected) >= max_matches:
                    break
            candidates = selected
        else:
            candidates = candidates[:1]

        results = []
        for score, x, y, width, height in candidates:
            results.append(((x + width / 2.0, y + height / 2.0), float(score)))
        return results

    @staticmethod
    def _collect(result, threshold, template_w, template_h, find_all, max_matches):
        """从匹配结果矩阵中提取候选点。"""
        import cv2
        import numpy as np

        height, width = result.shape[:2]
        if not find_all:
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if np.isfinite(max_val) and max_val >= threshold:
                return [(float(max_val), max_loc)]
            return []

        found = []
        work = result.copy()
        while len(found) < max_matches:
            _, max_val, _, max_loc = cv2.minMaxLoc(work)
            if not np.isfinite(max_val) or max_val < threshold:
                break
            found.append((float(max_val), max_loc))
            # 屏蔽的必须是模板真正覆盖的区域 [x, x+w) × [y, y+h)，
            # 之前以 x±w/2 为中心屏蔽，只会挡住一半，后续候选仍与已命中框
            # 高度重叠，最后在 _overlap 去重时被合并掉，导致“匹配全部”
            # 永远只返回 1 个结果。
            left = max(0, max_loc[0])
            right = min(width, max_loc[0] + template_w)
            top = max(0, max_loc[1])
            bottom = min(height, max_loc[1] + template_h)
            work[top:bottom, left:right] = -1.0
        return found

    # ─── 特征点匹配 ────────────────────────────────
    @staticmethod
    def _create_orb(nfeatures):
        """ORB 参数针对界面小图标调优。

        OpenCV 默认 edgeThreshold=31，会丢弃距边缘 31px 内的所有角点，
        导致 100px 以下的模板（游戏按钮/图标很常见）完全提取不到特征。
        """
        import cv2

        return cv2.ORB_create(
            nfeatures=nfeatures,
            scaleFactor=1.2,
            nlevels=8,
            edgeThreshold=8,
            patchSize=15,
            fastThreshold=10,
        )

    def _template_features(self, task):
        import cv2

        path = task.get("path", "")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None

        key = (path, mtime, "feature")
        if key in self._feature_cache:
            return self._feature_cache[key]

        source = self._load_template_source(task)
        if source is None:
            return None
        image = source[0]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        orb = self._create_orb(3000)
        keypoints, descriptors = orb.detectAndCompute(gray, None)
        data = (keypoints, descriptors, gray.shape)
        if len(self._feature_cache) > 200:
            self._feature_cache.clear()
        self._feature_cache[key] = data
        return data

    def _screen_features(self, ctx, region):
        import cv2

        image, offset = self._crop(ctx["image"], {"search_region": region})
        key = (
            int(round(region[0] * 1000)),
            int(round(region[1] * 1000)),
            int(round(region[2] * 1000)),
            int(round(region[3] * 1000)),
        )
        cached = ctx["orb_screen"].get(key)
        if cached is None:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
            orb = self._create_orb(5000)
            keypoints, descriptors = orb.detectAndCompute(gray, None)
            cached = (keypoints, descriptors, gray.shape, offset)
            if len(ctx["orb_screen"]) > 8:
                ctx["orb_screen"].clear()
            ctx["orb_screen"][key] = cached
        return cached

    def _match_feature(self, task, ctx):
        import cv2
        import numpy as np

        template_data = self._template_features(task)
        if template_data is None:
            self._warn_once(
                f"feature:{task.get('id')}",
                f"无法读取图片: {task.get('path', '')}",
            )
            return []
        keypoints_template, descriptors_template, template_shape = template_data
        keypoints_screen, descriptors_screen, screen_shape, offset = self._screen_features(
            ctx, task.get("search_region", FULL_REGION)
        )
        if (
            descriptors_template is None
            or descriptors_screen is None
            or len(keypoints_template) < 2
            or len(keypoints_screen) < 2
        ):
            return []

        matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
        required = int(task.get("min_matches", 12))
        try:
            matches = matcher.knnMatch(descriptors_template, descriptors_screen, k=2)
        except cv2.error:
            return []

        good = []
        for pair in matches:
            if len(pair) < 2:
                continue
            first, second = pair
            if first.distance < 0.75 * second.distance:
                good.append(first)

        if len(good) < required:
            return []

        source = np.float32(
            [keypoints_template[item.queryIdx].pt for item in good]
        ).reshape(-1, 1, 2)
        target = np.float32(
            [keypoints_screen[item.trainIdx].pt for item in good]
        ).reshape(-1, 1, 2)
        template_height, template_width = template_shape[:2]

        center = None
        if len(good) >= 4:
            try:
                homography, _ = cv2.findHomography(source, target, cv2.RANSAC, 5.0)
                if homography is not None:
                    point = np.float32([[[template_width / 2.0, template_height / 2.0]]])
                    transformed = cv2.perspectiveTransform(point, homography)[0][0]
                    center = (float(transformed[0]), float(transformed[1]))
            except cv2.error:
                center = None

        if center is None:
            dx = float(np.median(target[:, 0, 0] - source[:, 0, 0]))
            dy = float(np.median(target[:, 0, 1] - source[:, 0, 1]))
            center = (template_width / 2.0 + dx, template_height / 2.0 + dy)

        height, width = screen_shape[:2]
        if not (0 <= center[0] < width and 0 <= center[1] < height):
            return []
        # 返回 0~1 的置信度（特征点对数 / 最小要求），与图片匹配保持同一量纲，
        # 避免日志里出现 37.000 这种看起来像百分比的数字。
        confidence = min(1.0, float(len(good)) / float(max(1, required)))
        return [
            (
                (center[0] + offset[0], center[1] + offset[1]),
                confidence,
            )
        ]

    # ─── 文字识别 ──────────────────────────────────
    @staticmethod
    def _create_rapidocr():
        """返回 (RapidOCR 类, 后端名)；未安装时返回 (None, "")。"""
        try:
            from rapidocr import RapidOCR

            return RapidOCR, "rapidocr"
        except Exception:
            pass
        try:
            from rapidocr_onnxruntime import RapidOCR

            return RapidOCR, "rapidocr_onnxruntime"
        except Exception:
            return None, ""

    def _ensure_ocr(self):
        with self._ocr_lock:
            if (
                self._ocr_reader is not None
                and self._ocr_reader_key == self._ocr_model_key
            ):
                return self._ocr_reader
            if self._ocr_reader is not None:
                # 模型选择已改变，释放旧引擎后重新初始化。
                self._ocr_reader = None
                self._ocr_reader_key = None
                self._ocr_backend = ""
                self._ocr_error = None
            if self._ocr_error:
                return None

            factory, backend = self._create_rapidocr()
            if factory is not None:
                try:
                    import logging
                    logging.getLogger("RapidOCR").setLevel(logging.WARNING)

                    model = ocr_models.resolve_model(
                        self._ocr_model, self._ocr_det_path, self._ocr_rec_path
                    )
                    if model is None and self._ocr_model not in ("", "auto"):
                        name = ocr_models.describe_model_selection(
                            self._ocr_model, self._ocr_det_path, self._ocr_rec_path
                        )
                        self._notify_need_model(
                            f"所选文字识别模型（{name}）未安装或文件缺失，"
                            "已临时使用默认模型。请到“设置 → 文字识别模型（OCR）”"
                            "下载或导入模型。"
                        )

                    if model is not None:
                        self._log(f"正在初始化文字识别引擎（{model['label']}）...")
                        if backend == "rapidocr":
                            self._ocr_reader = factory(
                                params=ocr_models.build_rapidocr_params(model)
                            )
                        else:
                            # rapidocr_onnxruntime 2.x 使用显式模型参数
                            self._ocr_reader = factory(
                                det_model_path=str(model["det"]),
                                rec_model_path=str(model["rec"]),
                            )
                    else:
                        self._log("正在初始化文字识别引擎（RapidOCR）...")
                        self._ocr_reader = factory()

                    self._ocr_backend = backend
                    self._ocr_reader_key = self._ocr_model_key
                    self._log("文字识别引擎已就绪（RapidOCR，速度快）")
                    return self._ocr_reader
                except Exception as e:
                    self._log(f"RapidOCR 初始化失败，尝试 EasyOCR: {e}")

            try:
                import easyocr

                self._log(
                    "正在初始化文字识别引擎（EasyOCR）。已禁用自动下载模型，"
                    "若本地没有 EasyOCR 模型会立即报错并提示。"
                )
                self._ocr_reader = easyocr.Reader(
                    ["ch_sim", "en"], gpu=False, verbose=False, download_enabled=False
                )
                self._ocr_backend = "easyocr"
                self._ocr_reader_key = self._ocr_model_key
                self._log("文字识别引擎已就绪（EasyOCR）")
            except Exception as e:
                self._ocr_error = str(e)
                self._notify_need_model(
                    "缺少文字识别引擎或模型，文字识别任务无法运行。"
                    "推荐使用 RapidOCR：请到“设置 → 文字识别模型（OCR）”检测并下载 / 导入模型；"
                    "或运行 pip install rapidocr onnxruntime。"
                    "本程序不会在后台自动下载大型识别模型。"
                )
                self._log(f"文字识别初始化失败: {e}")
            return self._ocr_reader

    @staticmethod
    def _run_rapidocr(engine, image):
        """兼容 RapidOCR 3.x / 2.x（rapidocr_onnxruntime）的输出格式。"""
        output = engine(image)
        if output is None:
            return []

        # RapidOCR 3.x：RapidOCROutput(boxes=..., txts=..., scores=...)
        texts = getattr(output, "txts", None)
        if texts is not None:
            boxes = getattr(output, "boxes", None)
            scores = getattr(output, "scores", None)
            if boxes is None:
                boxes = [None] * len(texts)
            if scores is None:
                scores = [1.0] * len(texts)
            return list(zip(boxes, texts, scores))

        # RapidOCR 2.x：返回 (result, elapse)，result = [[box, text, score], ...]
        if isinstance(output, tuple):
            result = output[0] or []
            return [tuple(item[:3]) for item in result if len(item) >= 3]

        return []

    def _ocr_screen(self, ctx):
        if ctx.get("ocr_results") is not None:
            return ctx["ocr_results"]

        reader = self._ensure_ocr()
        if reader is None:
            ctx["ocr_results"] = []
            return ctx["ocr_results"]

        try:
            with self._ocr_lock:
                if self._ocr_backend == "easyocr":
                    raw_results = reader.readtext(
                        ctx["image"], detail=1, paragraph=False
                    )
                else:
                    raw_results = self._run_rapidocr(reader, ctx["image"])

            results = []
            for entry in raw_results:
                try:
                    bbox, text, confidence = entry[0], entry[1], entry[2]
                except (TypeError, IndexError, KeyError):
                    continue
                text = str(text).strip() if text is not None else ""
                if not text:
                    continue
                try:
                    xs = [float(point[0]) for point in bbox]
                    ys = [float(point[1]) for point in bbox]
                except Exception:
                    continue
                if not xs or not ys:
                    continue
                try:
                    score = float(confidence)
                except (TypeError, ValueError):
                    score = 0.0
                results.append({
                    "text": text,
                    "confidence": score,
                    "center": (sum(xs) / len(xs), sum(ys) / len(ys)),
                })
            ctx["ocr_results"] = results
        except Exception as e:
            # OCR 可能因为单帧图像或底层推理偶发失败，不要每轮都刷日志
            self._warn_once("ocr:runtime", f"文字识别失败: {e}")
            ctx["ocr_results"] = []
        return ctx["ocr_results"]

    def _match_text(self, task, ctx):
        target = task.get("text", "").strip()
        if not target:
            return []

        mode = task.get("match_mode", "contains")
        if mode not in TEXT_MODE_LABELS:
            mode = "contains"
        min_confidence = float(task.get("threshold", 0.5))

        pattern = None
        if mode == "regex":
            try:
                pattern = re.compile(target, re.IGNORECASE)
            except re.error as e:
                self._warn_once(
                    f"regex:{task.get('id')}",
                    f"文字正则表达式无效: {e}",
                )
                return []

        x1, y1, x2, y2 = _region_box(
            task.get("search_region", FULL_REGION), ctx["image"].shape
        )
        matched = []
        for item in self._ocr_screen(ctx):
            center_x, center_y = item["center"]
            # x2 / y2 是右开边界（不含），用 < 避免把区域外的边缘文字也算进来
            if not (x1 <= center_x < x2 and y1 <= center_y < y2):
                continue
            if item["confidence"] < min_confidence:
                continue
            text = item["text"].strip()
            if mode == "exact":
                ok = text.casefold() == target.casefold()
            elif mode == "regex":
                ok = bool(pattern.search(text))
            else:
                ok = target.casefold() in text.casefold()
            if ok:
                matched.append(item)

        if not matched:
            return []
        matched.sort(key=lambda item: item["confidence"], reverse=True)
        if not task.get("find_all", False):
            matched = matched[:1]
        else:
            matched = matched[: int(task.get("max_matches", 5))]
        return [(item["center"], item["confidence"]) for item in matched]

    # ─── 点击动作 ──────────────────────────────────
    def _perform_action(self, x, y, task):
        action = task.get("action", "left")
        if action == "none":
            return True
        if not self._capture:
            return False
        hold_ms = int(task.get("hold_ms", 300))

        if self._click_method == "foreground":
            # 前台点击依赖屏幕坐标，必须先确保目标窗口真的在最前面；
            # 否则鼠标可能点到覆盖在目标之上的其它窗口。
            self._capture.bring_to_front()
            screen_x, screen_y = self._capture.client_to_screen(x, y)
            screen_click(screen_x, screen_y, action, hold_ms, self._stop_event)
            return True

        if not self._capture.post_click(x, y, action, hold_ms, self._stop_event):
            self._warn_once(
                "post_click",
                "后台点击失败，目标窗口可能需要管理员权限；可改用「前台鼠标点击」",
            )
            return False
        return True
