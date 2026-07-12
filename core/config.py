import json
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import List

CONFIG_PATH = Path(__file__).parent.parent / "config.json"


@dataclass
class ClickProfile:
    name: str = "默认"
    click_type: str = "left"
    interval_ms: int = 100
    total_clicks: int = 0
    random_offset_ms: int = 0
    click_position: str = "cursor"


@dataclass
class AppConfig:
    profiles: List[ClickProfile] = field(default_factory=lambda: [ClickProfile()])
    active_profile: int = 0
    hotkey_start: str = "F6"
    hotkey_stop: str = "F8"
    hotkey_pause: str = "F9"
    minimize_to_tray: bool = True
    auto_start: bool = False
    theme: str = "dark"

    @property
    def current_profile(self) -> ClickProfile:
        if 0 <= self.active_profile < len(self.profiles):
            return self.profiles[self.active_profile]
        return self.profiles[0] if self.profiles else ClickProfile()


class Config:
    def __init__(self):
        self._data: AppConfig = AppConfig()
        self.load()

    def load(self):
        if CONFIG_PATH.exists():
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self._data = AppConfig(**{
                    k: v for k, v in raw.items()
                    if k in AppConfig.__dataclass_fields__
                })
                if "profiles" in raw:
                    self._data.profiles = [
                        ClickProfile(**p) for p in raw["profiles"]
                    ]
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
