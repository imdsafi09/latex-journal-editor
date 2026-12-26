"""One shape for every message shown to the user."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        return {"error": 0, "warning": 1, "info": 2}[self.value]


@dataclass
class Diagnostic:
    severity: Severity
    message: str
    file: str = ""
    line: int = 0  # 1-based, 0 = unknown
    code: str = ""
    source: str = ""  # lint | build | compliance | bibliography ...
    hint: str = ""
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d
