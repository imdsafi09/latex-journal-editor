"""Comments and tracked changes, kept beside the project and never in the source."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..core.fsutil import write_atomic
from ..latex.edits import Edit, apply
from .history import Hunk, word_diff
from .model import META


@dataclass
class Comment:
    file: str
    quote: str
    before: str
    after: str
    text: str
    author: str = ""
    time: float = field(default_factory=time.time)
    resolved: bool = False
    replies: list[dict] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def locate(self, text: str) -> tuple[int, int] | None:
        """Find the quoted passage again after edits, using the text around it."""
        if not self.quote:
            i = text.find(self.before + self.after)
            return (i + len(self.before),) * 2 if i >= 0 and self.before + self.after else None
        best, score = None, -1
        i = text.find(self.quote)
        while i >= 0:
            s = _common_suffix(text[max(0, i - 60) : i], self.before) + _common_prefix(text[i + len(self.quote) : i + len(self.quote) + 60], self.after)
            if s > score:
                best, score = i, s
            i = text.find(self.quote, i + 1)
        if best is not None:
            return best, best + len(self.quote)
        a = text.find(self.before[-25:]) if len(self.before) > 8 else -1
        b = text.find(self.after[:25], a) if a >= 0 and len(self.after) > 8 else -1
        if a >= 0 and b >= 0 and b - a < len(self.quote) * 3 + 400:
            return a + len(self.before[-25:]), b
        return None


def _common_prefix(a: str, b: str) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def _common_suffix(a: str, b: str) -> int:
    return _common_prefix(a[::-1], b[::-1])


class Review:
    def __init__(self, root: Path):
        self.root, self.path = Path(root), Path(root) / META / "review.json"
        self.comments: list[Comment] = []
        self.baseline: dict[str, str] = {}  # file -> text when tracking started
        try:
            d = json.loads(self.path.read_text("utf-8"))
            self.comments = [Comment(**c) for c in d.get("comments", [])]
            self.baseline = d.get("baseline", {})
        except (OSError, ValueError, TypeError):
            pass

    def save(self) -> None:
        write_atomic(self.path, json.dumps({"comments": [asdict(c) for c in self.comments], "baseline": self.baseline}, ensure_ascii=False).encode())

    def add(self, file: str, text: str, a: int, b: int, note: str, author: str = "") -> Comment:
        c = Comment(file, text[a:b], text[max(0, a - 60) : a], text[b : b + 60], note, author)
        self.comments.append(c)
        self.save()
        return c

    # -- tracked changes ------------------------------------------------------
    @property
    def tracking(self) -> bool:
        return bool(self.baseline)

    def start(self, texts: dict[str, str]) -> None:
        self.baseline = dict(texts)
        self.save()

    def stop(self) -> None:
        self.baseline = {}
        self.save()

    def changes(self, file: str, text: str) -> list[Hunk]:
        base = self.baseline.get(file)
        return word_diff(base, text) if base is not None else []

    def accept(self, file: str, h: Hunk) -> None:
        """The change becomes part of the baseline."""
        self.baseline[file] = apply(self.baseline[file], [Edit(h.a0, h.a1, h.new)])
        self.save()

    @staticmethod
    def reject(h: Hunk) -> Edit:
        """The edit that takes the change back in the current text."""
        return Edit(h.b0, h.b1, h.old)

    def marked(self, file: str, text: str) -> str:
        """Source with \\added and \\deleted markup (package changes), for a printed comparison."""
        es = []
        for h in self.changes(file, text):
            if any(x in h.old + h.new for x in ("\\begin", "\\end", "\\item", "&", "\\section", "\n\n", "%")) or h.old.count("{") != h.old.count("}") or h.new.count("{") != h.new.count("}"):
                continue
            es.append(Edit(h.b0, h.b1, (f"\\replaced{{{h.new}}}{{{h.old}}}" if h.old.strip() and h.new.strip() else f"\\added{{{h.new}}}" if h.new.strip() else f"\\deleted{{{h.old}}}")))
        return apply(text, es)
