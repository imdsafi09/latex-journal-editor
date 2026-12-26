"""Reads SyncTeX files: source line to PDF position and back."""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass, field
from pathlib import Path

SP = 65781.76  # scaled points per PDF point


@dataclass
class Box:
    tag: int
    line: int
    x: float
    y: float  # baseline, from the top of the page, PDF points
    w: float = 0.0
    h: float = 0.0
    d: float = 0.0
    kind: str = "x"


@dataclass
class Hit:
    page: int  # 1-based
    x: float
    y: float  # top
    w: float
    h: float


@dataclass
class SyncTeX:
    base: Path
    inputs: dict[int, str] = field(default_factory=dict)
    pages: dict[int, list[Box]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, base: Path) -> SyncTeX | None:
        """``path`` without or with .gz; ``base`` is the folder TeX ran in."""
        try:
            for p in (Path(str(path) + ".gz"), path):
                if p.is_file():
                    raw = p.read_bytes()
                    if raw[:2] == b"\x1f\x8b":
                        raw = gzip.decompress(raw)
                    return cls.parse(raw.decode("utf-8", "replace"), base)
        except (OSError, EOFError, ValueError):
            pass
        return None

    @classmethod
    def parse(cls, text: str, base: Path) -> SyncTeX:
        s = cls(base)
        mag, unit, xo, yo = 1000.0, 1.0, 0.0, 0.0
        cur: list[Box] | None = None
        num = re.compile(r"[-\d]+")
        last_v = 0
        scale = 1 / SP
        for line in text.splitlines():
            if not line:
                continue
            c = line[0]
            if c == "I" and line.startswith("Input:"):
                _, tag, name = line.split(":", 2)
                s.inputs[int(tag)] = name
            elif c == "M" and line.startswith("Magnification:"):
                mag = float(line[14:])
            elif c == "U" and line.startswith("Unit:"):
                unit = float(line[5:])
            elif c == "X" and line.startswith("X Offset:"):
                xo = float(line[9:])
            elif c == "Y" and line.startswith("Y Offset:"):
                yo = float(line[9:])
            elif c == "{":
                cur = s.pages.setdefault(int(line[1:]), [])
                scale = unit * mag / 1000 / SP
            elif c == "}":
                cur = None
            elif cur is not None and c in "[(hvxkg$r":
                # tag,line(,col)?:h,v(:W,H,D)?   v may be "=", meaning "as before"
                parts = line[1:].split(":")
                if len(parts) < 2:
                    continue
                t = num.findall(parts[0])
                hv = parts[1].split(",")
                try:
                    v = last_v if hv[1] == "=" else int(hv[1])
                    last_v = v
                    b = Box(int(t[0]), int(t[1]), int(hv[0]) * scale + xo / SP, v * scale + yo / SP, kind=c)
                    if len(parts) > 2:
                        dims = [int(q) * scale for q in num.findall(parts[2])]
                        b.w = dims[0] if dims else 0
                        if len(dims) == 3:
                            b.h, b.d = dims[1], dims[2]
                    cur.append(b)
                except (IndexError, ValueError):
                    continue
        return s

    def _path(self, tag: int) -> Path | None:
        n = self.inputs.get(tag)
        if not n:
            return None
        p = Path(n)
        return (p if p.is_absolute() else self.base / p).resolve()

    def _tags(self, file: Path) -> set[int]:
        f = str(Path(file).resolve()).lower()
        return {t for t in self.inputs if str(self._path(t)).lower() == f}

    def forward(self, file: Path, line: int) -> list[Hit]:
        """Places in the PDF that show a source line."""
        tags = self._tags(file)
        if not tags:
            return []
        best: int | None = None
        for boxes in self.pages.values():
            for b in boxes:
                if b.tag in tags and b.kind in "hxkg$(" and (best is None or _dist(b.line, line) < _dist(best, line)):
                    best = b.line
        if best is None:
            return []
        hits: list[Hit] = []
        empty: list[Hit] = []  # rows without any text line, such as the start of a theorem
        for page, boxes in sorted(self.pages.items()):
            rows: dict[int, list[Box]] = {}
            for b in boxes:
                if b.tag in tags and b.line == best and b.kind in "hxkg$(":
                    rows.setdefault(round(b.y), []).append(b)
            lines = [b for b in boxes if b.kind in "(h" and b.w > 0 and 2 < b.h <= 60]
            for y, bs in sorted(rows.items()):
                x0 = min(b.x for b in bs)
                x1 = max(b.x + max(b.w, 0) for b in bs)
                h = max((b.h for b in bs if b.kind in "(h"), default=0) or 9
                d = max((b.d for b in bs if b.kind in "(h"), default=0) or 2.5
                if h > 60:  # an outer box, not a line of text
                    h, d = 9, 2.5
                real = any(b.w > 0 for b in bs) or any(abs(z.y - y) < 1.5 and z.x - 1 <= x0 <= z.x + z.w + 1 for z in lines)
                (hits if real else empty).append(Hit(page, x0, y - h, max(x1 - x0, 12), h + d))
        return hits or empty

    def inverse(self, page: int, x: float, y: float) -> tuple[Path, int] | None:
        """Source file and line for a point on a page."""
        boxes = self.pages.get(page, [])
        best, score = None, None
        # Smallest horizontal box that contains the point, then the closest record in it.
        area = None
        frame = None
        for b in boxes:
            if b.kind in "(h" and b.w > 0 and b.h <= 60 and b.x - 2 <= x <= b.x + b.w + 2 and b.y - b.h - 2 <= y <= b.y + b.d + 2:
                a = b.w * (b.h + b.d + 1)
                if area is None or a < area:
                    area, frame = a, b
        for b in boxes:
            if b.kind == "[" or not self._user(b.tag):
                continue
            inside = frame is not None and abs(b.y - frame.y) < 1.5 and frame.x - 1 <= b.x <= frame.x + frame.w + 1
            dy = 0 if inside else abs(b.y - y) * 6
            sc = (0 if inside else 1000) + dy + abs((b.x if b.kind != "(" else b.x + b.w / 2) - x) + (40 if b.kind == "(" else 0)
            if score is None or sc < score:
                best, score = b, sc
        if best and (p := self._path(best.tag)):
            return p, best.line
        return None

    def _user(self, tag: int) -> bool:
        n = self.inputs.get(tag, "").lower()
        return not n.endswith((".sty", ".cls", ".aux", ".toc", ".out", ".def", ".clo", ".cfg", ".fd"))


def _dist(a: int, want: int) -> float:
    # A paragraph's records carry its last lines, so slightly later is better than earlier.
    return a - want if a >= want else (want - a) * 1.5
