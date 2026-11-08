import json
import logging
import os
import sys
from pathlib import Path
from dataclasses import dataclass, field, asdict

APP_VERSION = "1.1.0"


def _app_root() -> Path:
    """可写的程序目录。

    PyInstaller 打包后 ``__file__`` 指向临时解压目录，配置 / 模板 / 录像必须
    放在 exe 同目录才能持久化；源码运行时仍然是项目根目录。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT = _app_root()

CONFIG_PATH = APP_ROOT / "config.json"
TEMPLATES_DIR = APP_ROOT / "templates"
RECORDS_DIR = APP_ROOT / "records"


def resource_path(relative: str) -> Path:
    """只读资源（图标、样式等）路径，打包后从 exe 内置资源目录读取。"""
    base = Path(getattr(sys, "_MEIPASS", APP_ROOT))
    return base / relative


@dataclass
class AppConfig:
    # 连点器
    click_interval_ms: int = 100
    click_total: int = 0
    click_random_ms: int = 0
    click_button: str = "left"
    click_mode: str = "single"
    click_pos_mode: str = "current"
    click_pos_x: int = 0
    click_pos_y: int = 0
    # 识图
    match_threshold: float = 0.8
    match_interval_ms: int = 500
    match_templates_dir: str = ""
    match_tasks: list = field(default_factory=list)
    match_loops: int = 0
    match_window_title: str = ""
    match_window_class: str = ""
    match_capture_method: str = "auto"
    match_click_method: str = "background"
    # 文字识别模型（auto = RapidOCR 默认模型）
    ocr_model: str = "auto"
    ocr_det_path: str = ""
    ocr_rec_path: str = ""
    # 回放
    play_repeat: int = 1
    play_speed: float = 1.0
    record_mode: str = "both"
    # 键盘
    key_interval_ms: int = 100
    key_repeat: int = 1
    key_input_mode: int = 0
    key_text: str = ""
    # 快捷键（按功能）
    hk_clicker: str = "F6"
    hk_matcher: str = "F7"
    hk_recorder: str = "F5"
    hk_keyboard: str = "F10"
    hk_stop: str = "F8"
    hk_capture_pos: str = "F9"
    hk_jump_pos: str = "F11"
    # 通用
    close_to_tray: bool = True
    auto_start_boot: bool = False
    auto_check_update: bool = True
    log_max_lines: int = 500


class Config:
    def __init__(self):
        self._data = AppConfig()
        self.load()
        TEMPLATES_DIR.mkdir(exist_ok=True)
        RECORDS_DIR.mkdir(exist_ok=True)

    @staticmethod
    def _coerce(value, default):
        """把配置文件里的值转换成字段期望的类型。

        手工编辑或旧版本留下的非法类型（例如把数字写成字符串、把列表写成 null）
        不应该让程序在启动时崩溃，转换失败时回退到默认值。
        """
        if value is None:
            # null 不能变成字符串 "None"（会污染快捷键、窗口标题等字段）
            return default
        if isinstance(default, bool):
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on", "是")
            return bool(value)
        if isinstance(default, int):
            # bool 是 int 的子类，JSON 里的 true 不能当作 1 混进数字字段
            if isinstance(value, bool):
                return int(value)
            # 1e400 / inf 转 int 会抛 OverflowError，由调用方视为非法并保留默认值
            return int(value)
        if isinstance(default, float):
            if isinstance(value, bool):
                return float(value)
            result = float(value)
            # NaN / inf 写回 JSON 会变成非法字面量，直接回退默认值
            if result != result or result in (float("inf"), float("-inf")):
                return default
            return result
        if isinstance(default, str):
            if isinstance(value, str):
                return value
            if isinstance(value, (dict, list)):
                # 列表/字典塞进字符串字段只会污染窗口标题、快捷键等，回退默认值
                return default
            return str(value)
        if isinstance(default, list):
            return value if isinstance(value, list) else list(default)
        return value

    def load(self):
        if not CONFIG_PATH.exists():
            return
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raise ValueError("配置根节点不是对象")
        except Exception as e:
            # 配置损坏时先备份，避免下一次保存把用户的真实配置直接覆盖掉
            logging.warning(f"配置文件无法读取，已备份并使用默认值: {e}")
            try:
                backup = CONFIG_PATH.with_suffix(CONFIG_PATH.suffix + ".broken")
                os.replace(CONFIG_PATH, backup)
                logging.warning(f"损坏的配置已备份到: {backup}")
            except OSError:
                pass
            self._data = AppConfig()
            return

        defaults = AppConfig()
        values = {}
        for name in vars(defaults):
            if name not in raw:
                continue
            try:
                values[name] = self._coerce(raw[name], getattr(defaults, name))
            except (TypeError, ValueError, OverflowError):
                # 单个字段非法只跳过它，其余配置继续保留
                continue
        try:
            self._data = AppConfig(**values)
        except TypeError:
            self._data = AppConfig()

    def save(self):
        return self._write(asdict(self._data))

    @staticmethod
    def _write(payload) -> bool:
        # 先写临时文件再替换，避免写到一半崩溃导致配置损坏。
        # 磁盘只读/被杀软锁定等情况下只记录日志，不能因为保存失败让界面操作崩溃。
        tmp_path = CONFIG_PATH.with_suffix(CONFIG_PATH.suffix + ".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, CONFIG_PATH)
            return True
        except (OSError, TypeError, ValueError) as e:
            logging.warning(f"保存配置失败: {e}")
            return False
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    @property
    def data(self) -> AppConfig:
        return self._data

    def update(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self._data, k):
                setattr(self._data, k, v)
        self.save()

    def update_many(self, **kwargs):
        """一次修改多个配置项，只触发一次磁盘写入。

        页面保存时每调用一次 update() 就要重写一遍完整配置（含所有识别任务），
        任务多时会造成明显的卡顿；而且 update() 不接受未知字段，调用方写错
        字段名时会被静默忽略。这里返回被忽略的字段名，方便排查。
        """
        skipped = []
        for k, v in kwargs.items():
            if hasattr(self._data, k):
                setattr(self._data, k, v)
            else:
                skipped.append(k)
        self.save()
        return skipped
