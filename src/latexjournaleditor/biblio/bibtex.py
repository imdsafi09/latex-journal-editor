"""A lossless BibTeX reader and span-based writer."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Entry:
    type: str
    key: str
    fields: dict[str, str] = field(default_factory=dict)  # names in lower case, values without outer braces
    start: int = 0
    end: int = 0
    spans: dict[str, tuple[int, int]] = field(default_factory=dict)  # value spans including delimiters

    def get(self, name: str, default: str = "") -> str:
        return self.fields.get(name, default)

    @property
    def year(self) -> str:
        y = self.get("year") or self.get("date")[:4]
        return y if re.fullmatch(r"\d{4}", y) else ""

    @property
    def doi(self) -> str:
        return clean_doi(self.get("doi")) or clean_doi(self.get("url"))


@dataclass
class BibFile:
    text: str
    entries: list[Entry] = field(default_factory=list)
    strings: dict[str, str] = field(default_factory=dict)
    issues: list[tuple[str, int]] = field(default_factory=list)

    def entry(self, key: str) -> Entry | None:
        return next((e for e in self.entries if e.key == key), None)


MONTHS = {m: m for m in "jan feb mar apr may jun jul aug sep oct nov dec".split()}


def clean_doi(s: str) -> str:
    m = re.search(r"10\.\d{4,9}/[^\s{}\"<>]+", s.replace("\\_", "_").replace("\\%", "%"))
    return m[0].rstrip(".,;") if m else ""


def _value(t: str, i: int, strings: dict[str, str]) -> tuple[str, int, bool]:
    """Value at ``i``: braces, quotes, number or macro, with # concatenation."""
    out, n = [], len(t)
    while True:
        while i < n and t[i].isspace():
            i += 1
        if i >= n:
            return "".join(out), i, False
        c = t[i]
        if c == "{":
            d, j = 0, i
            while j < n:
                if t[j] == "\\":
                    j += 2
                    continue
                if t[j] == "{":
                    d += 1
                elif t[j] == "}":
                    d -= 1
                    if d == 0:
                        break
                j += 1
            if j >= n:
                return "".join(out), i, False
            out.append(t[i + 1 : j])
            i = j + 1
        elif c == '"':
            d, j = 0, i + 1
            while j < n and not (t[j] == '"' and d == 0 and t[j - 1] != "\\"):
                d += (t[j] == "{") - (t[j] == "}")
                j += 1
            if j >= n:
                return "".join(out), i, False
            out.append(t[i + 1 : j])
            i = j + 1
        else:
            m = re.compile(r"[^\s,#{}()\"]+").match(t, i)
            if not m:
                return "".join(out), i, False
            out.append(strings.get(m[0].lower(), m[0]))
            i = m.end()
        k = i
        while k < n and t[k].isspace():
            k += 1
        if k < n and t[k] == "#":
            i = k + 1
            continue
        return "".join(out), i, True


def parse_bib(text: str) -> BibFile:
    b = BibFile(text, strings=dict(MONTHS))
    i = 0
    head = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")
    name = re.compile(r"\s*,?\s*([A-Za-z][\w:.+\-]*)\s*=\s*")
    while m := head.search(text, i):
        kind = m[1].lower()
        close = "}" if m[2] == "{" else ")"
        if kind in ("comment", "preamble"):
            _, i, ok = _value(text, m.end() - 1, b.strings) if m[2] == "{" else ("", m.end(), True)
            i = max(i, m.end())
            continue
        if kind == "string":
            if (n := name.match(text, m.end())) :
                v, i, _ = _value(text, n.end(), b.strings)
                b.strings[n[1].lower()] = v
            else:
                i = m.end()
            continue
        km = re.compile(r"\s*([^,\s{}()=\"]+)\s*(,|(?=[})]))").match(text, m.end())
        if not km:
            b.issues.append((f"@{m[1]} entry without a key", m.start()))
            i = m.end()
            continue
        e = Entry(m[1], km[1], start=m.start())
        i = km.end()
        ok = True
        while n := name.match(text, i):
            v, j, ok = _value(text, n.end(), b.strings)
            if not ok:
                b.issues.append((f"Field {n[1]} of {e.key} is not closed", n.start()))
                break
            f = n[1].lower()
            if f in e.fields:
                b.issues.append((f"Field {f} appears twice in {e.key}", n.start()))
            else:
                e.fields[f] = v
                e.spans[f] = (n.end(), j)
            i = j
        c = re.compile(r"[\s,]*" + re.escape(close)).match(text, i)
        if c:
            i = c.end()
        elif ok:
            b.issues.append((f"Entry {e.key} is not closed, or a comma is missing after a field", i))
            nxt = re.compile(r"\n\s*@").search(text, i)
            i = nxt.start() if nxt else len(text)
        e.end = i
        b.entries.append(e)
    return b


ORDER = ["author", "editor", "title", "booktitle", "journal", "year", "month", "volume", "number", "pages", "publisher", "address", "edition", "series", "doi", "url", "note"]


def format_entry(type_: str, key: str, fields: dict[str, str]) -> str:
    names = [f for f in ORDER if fields.get(f)] + [f for f in fields if f not in ORDER and fields[f]]
    w = max((len(n) for n in names), default=0)
    return f"@{type_}{{{key},\n" + "".join(f"  {n.ljust(w)} = {{{fields[n]}}},\n" for n in names) + "}\n"


# biblatex field and type names that BibTeX styles do not know
FIELD_MAP = {"journaltitle": "journal", "location": "address", "institution": "institution"}
TYPE_MAP = {"online": "misc", "report": "techreport", "thesis": "phdthesis", "collection": "book", "mvbook": "book", "dataset": "misc", "software": "misc", "electronic": "misc"}


def biblatex_to_bibtex(text: str) -> tuple[str, int]:
    """Rename fields and types; values stay as they are. Returns (text, entries changed)."""
    from ..latex.edits import Edit, apply

    b = parse_bib(text)
    es: list[Edit] = []
    changed = 0
    for e in b.entries:
        n0 = len(es)
        if e.type.lower() in TYPE_MAP:
            new = TYPE_MAP[e.type.lower()]
            if e.type.lower() == "thesis" and re.search(r"master|msc", e.get("type"), re.I):
                new = "mastersthesis"
            es.append(Edit(e.start + 1, e.start + 1 + len(e.type), new))
        for f, (a, _) in e.spans.items():
            head = text.rfind("=", 0, a)
            m = re.search(r"([A-Za-z]+)\s*$", text[:head])
            if f in ("journaltitle", "location") and FIELD_MAP[f] not in e.fields and m:
                es.append(Edit(m.start(1), m.end(1), FIELD_MAP[f]))
            elif f == "date" and "year" not in e.fields and m and re.match(r"\d{4}", e.fields[f]):
                es.append(Edit(m.start(1), m.end(1), "year"))
                if len(e.fields[f]) > 4:
                    es.append(Edit(a, e.spans[f][1], "{" + e.fields[f][:4] + "}"))
        changed += len(es) > n0
    return apply(text, es), changed
