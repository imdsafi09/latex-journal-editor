"""Application settings: a JSON file with defaults, written atomically."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from . import paths
from .fsutil import write_atomic

DEFAULTS: dict[str, Any] = {
    "theme": "light",
    "editor.font": "Cascadia Mono",
    "editor.font_size": 11,
    "editor.wrap": True,
    "editor.tab_width": 2,
    "editor.autoclose": True,
    "editor.current_line": True,
    "visual.font_size": 12.5,
    "author": "",
    "autosave.on": False,
    "autosave.seconds": 30,
    "snapshot.minutes": 10,
    "build.auto": False,
    "build.auto_delay_ms": 1500,
    "build.timeout": 240,
    "build.max_passes": 5,
    "build.memory_mb": 4096,
    "tex.distribution": "auto",
    "tex.install_missing": "ask",  # ask | always | never
    "tex.repository": "https://mirror.ctan.org/systems/texlive/tlnet",
    "ai.provider": "off",
    "ai.model": "",
    "ai.base_url": "",
    "updates.check": False,
    "updates.feed": "https://api.github.com/repos/imdsafi09/latex-journal-editor/releases/latest",
    "layout": {},
    "layouts": {},
    "recent": [],
    "shortcuts": {},
    "crossref.mailto": "",
}


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or paths.data_dir() / "settings.json"
        self._d: dict[str, Any] = {}
        try:
            loaded = json.loads(self.path.read_text("utf-8"))
            if isinstance(loaded, dict):
                self._d = loaded
        except (OSError, ValueError):
            pass

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._d:
            return self._d[key]
        return copy.deepcopy(DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        if self._d.get(key) == value and key in self._d:
            return
        self._d[key] = value
        self.save()

    def save(self) -> None:
        write_atomic(self.path, json.dumps(self._d, indent=1, ensure_ascii=False).encode("utf-8"))

    def add_recent(self, path: str) -> None:
        r = [p for p in self.get("recent") if p != path]
        self.set("recent", [path, *r][:15])
