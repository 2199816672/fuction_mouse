import json
from pathlib import Path
from dataclasses import dataclass, field, asdict

APP_VERSION = "1.0.0"

CONFIG_PATH = Path(__file__).parent.parent / "config.json"
TEMPLATES_DIR = Path(__file__).parent.parent / "templates"
RECORDS_DIR = Path(__file__).parent.parent / "records"


@dataclass
class AppConfig:
    # 连点器
    click_interval_ms: int = 100
    click_total: int = 0
    click_random_ms: int = 0
    click_button: str = "left"
    # 识图
    match_threshold: float = 0.8
    match_interval_ms: int = 500
    match_templates_dir: str = ""
    # 回放
    play_repeat: int = 1
    play_speed: float = 1.0
    # 键盘
    key_interval_ms: int = 100
    key_repeat: int = 1
    # 快捷键（按功能）
    hk_clicker: str = "F6"
    hk_matcher: str = "F7"
    hk_recorder: str = "F5"
    hk_keyboard: str = "F10"
    hk_stop: str = "F8"
    # 通用
    minimize_to_tray: bool = True
    # 设置页
    close_to_tray: bool = True
    auto_start_boot: bool = False
    auto_check_update: bool = True
    show_click_feedback: bool = True
    log_max_lines: int = 500


class Config:
    def __init__(self):
        self._data = AppConfig()
        self.load()
        TEMPLATES_DIR.mkdir(exist_ok=True)
        RECORDS_DIR.mkdir(exist_ok=True)

    def load(self):
        if CONFIG_PATH.exists():
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                fields = {f.name for f in AppConfig.__dataclass_fields__.values()}
                self._data = AppConfig(**{k: v for k, v in raw.items() if k in fields})
            except Exception:
                self._data = AppConfig()

    def save(self):
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(asdict(self._data), f, ensure_ascii=False, indent=2)

    @property
    def data(self) -> AppConfig:
        return self._data

    def update(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self._data, k):
                setattr(self._data, k, v)
        self.save()
