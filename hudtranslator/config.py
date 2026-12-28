from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .languages import NAMES, SOURCES

DEFAULT_HOTKEYS = {
    "select": "Ctrl+Alt+R",
    "live": "Ctrl+Alt+T",
    "mode": "Ctrl+Alt+D",
    "type": "Ctrl+Alt+K",
    "hide": "Ctrl+Alt+H",
}


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return base / "HUDTranslator"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "hud-translator"


@dataclass
class Config:
    source: str = "auto"
    target: str = "en"
    write_to: str = ""  # language the composer types in, empty to follow the source
    mode: str = "inplace"  # or "captions"
    api_key: str = ""
    text_scale: float = 1.0
    interval: float = 0.25
    live_glass: bool = True
    bar_pos: list[int] | None = None
    caption_pos: list[int] | None = None
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))

    def __post_init__(self) -> None:
        """Hand-edited or outdated files should degrade to defaults, not crash."""
        if self.source not in SOURCES:
            self.source = "auto"
        if self.target not in NAMES or self.target == "auto":
            self.target = "en"
        if self.write_to not in NAMES or self.write_to == "auto":
            self.write_to = ""
        if self.mode not in ("inplace", "captions"):
            self.mode = "inplace"
        self.api_key = self.api_key.strip() if isinstance(self.api_key, str) else ""
        self.text_scale = _clamp(self.text_scale, 0.7, 1.6, 1.0)
        self.interval = _clamp(self.interval, 0.1, 5.0, 0.25)
        self.live_glass = bool(self.live_glass)
        self.bar_pos = _point(self.bar_pos)
        self.caption_pos = _point(self.caption_pos)
        saved = self.hotkeys if isinstance(self.hotkeys, dict) else {}
        self.hotkeys = {
            k: saved[k] if isinstance(saved.get(k), str) else v
            for k, v in DEFAULT_HOTKEYS.items()
        }

    @property
    def writing_language(self) -> str:
        """Empty when there's nothing sensible to assume and the user has to pick."""
        return self.write_to or (self.source if self.source != "auto" else "")

    @property
    def effective_api_key(self) -> str:
        return os.environ.get("GOOGLE_TRANSLATE_API_KEY", "").strip() or self.api_key

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or data_dir() / "config.json"
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self, path: Path | None = None) -> None:
        path = path or data_dir() / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), "utf-8")
        os.replace(tmp, path)


def _clamp(value, low: float, high: float, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return default
    return float(min(high, max(low, value)))


def _point(value) -> list[int] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        if all(isinstance(v, int) and not isinstance(v, bool) for v in value):
            return list(value)
    return None
