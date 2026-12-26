"""Changes to a text, expressed as replaced spans."""

from __future__ import annotations

import difflib
from dataclasses import dataclass


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    text: str
    why: str = ""


class OverlapError(ValueError):
    pass


def ordered(edits: list[Edit]) -> list[Edit]:
    es = sorted(edits, key=lambda e: (e.start, e.end))
    for a, b in zip(es, es[1:]):
        if b.start < a.end:
            raise OverlapError(f"edits overlap at {b.start}: {a!r} / {b!r}")
    return es


def apply(text: str, edits: list[Edit]) -> str:
    out, pos = [], 0
    for e in ordered(edits):
        out += [text[pos : e.start], e.text]
        pos = e.end
    out.append(text[pos:])
    return "".join(out)


def map_pos(pos: int, edits: list[Edit]) -> int:
    """Where a position ends up after the edits."""
    shift = 0
    for e in ordered(edits):
        if e.end <= pos:
            shift += len(e.text) - (e.end - e.start)
        elif e.start < pos:
            return e.start + shift + min(pos - e.start, len(e.text))
    return pos + shift


def minimal(old: str, new: str) -> Edit | None:
    """The single smallest edit that turns ``old`` into ``new``."""
    if old == new:
        return None
    a, n = 0, min(len(old), len(new))
    while a < n and old[a] == new[a]:
        a += 1
    b = 0
    while b < n - a and old[-1 - b] == new[-1 - b]:
        b += 1
    return Edit(a, len(old) - b, new[a : len(new) - b])


def line_diff(old: str, new: str) -> list[tuple[str, int, int, int, int]]:
    return difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False).get_opcodes()
