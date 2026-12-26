"""Outline, labels, citations and other facts about one parsed file."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import specs
from .parser import Document, Env, Macro, Math, Text, Verb, to_plain

FLOATS = {"figure", "figure*", "table", "table*", "algorithm", "algorithm*", "sidewaysfigure", "sidewaystable", "wrapfigure", "wraptable", "longtable"}


@dataclass
class OutlineItem:
    level: int
    title: str
    start: int
    kind: str = "section"  # section, figure, table, equation, ...
    label: str = ""
    children: list[OutlineItem] = field(default_factory=list)


@dataclass
class Facts:
    outline: list[OutlineItem] = field(default_factory=list)
    labels: dict[str, list[int]] = field(default_factory=dict)
    refs: list[tuple[str, int]] = field(default_factory=list)
    cites: list[tuple[str, int]] = field(default_factory=list)
    graphics: list[tuple[str, int]] = field(default_factory=list)
    inputs: list[tuple[str, int]] = field(default_factory=list)
    bibs: list[tuple[str, int]] = field(default_factory=list)
    bibitems: dict[str, int] = field(default_factory=dict)
    packages: list[tuple[str, str, int]] = field(default_factory=list)
    others: list[tuple[str, int]] = field(default_factory=list)  # other files read (listings, data)
    graphics_dirs: list[str] = field(default_factory=list)


def split_keys(s: str) -> list[str]:
    return [k.strip() for k in re.sub(r"%[^\n]*\n", "", s).split(",") if k.strip()]


def facts(doc: Document) -> Facts:
    f = Facts()
    flat: list[OutlineItem] = []
    for n in doc.live():
        if isinstance(n, Macro):
            name = n.name
            if name == "graphicspath":
                f.graphics_dirs += re.findall(r"\{([^{}]*)\}", n.arg())
            if name in specs.SECTIONS and n.mand:
                flat.append(OutlineItem(specs.SECTIONS[name], " ".join(to_plain(n.mand[0].children).split()) or "(untitled)", n.start))
            elif name == "label" and n.mand:
                f.labels.setdefault(n.arg().strip(), []).append(n.start)
            elif name in specs.REF and n.mand:
                f.refs += [(k, n.start) for k in split_keys(n.arg())]
            elif name in specs.CITE and n.mand:
                f.cites += [(k, n.start) for k in split_keys(n.arg()) if k != "*"]
            elif name in ("includegraphics", "includesvg") and n.mand:
                f.graphics.append((n.arg().strip().strip('"'), n.start))
            elif name in ("input", "include", "subfile") and n.mand:
                f.inputs.append((n.arg().strip().strip('"'), n.start))
            elif name == "bibliography" and n.mand:
                f.bibs += [(k, n.start) for k in split_keys(n.arg())]
            elif name == "addbibresource" and n.mand:
                f.bibs.append((n.arg().strip(), n.start))
            elif name == "bibitem" and n.mand:
                f.bibitems[n.arg().strip()] = n.start
            elif name in ("usepackage", "RequirePackage") and n.mand:
                f.packages += [(k, n.opt[0].inner if n.opt and n.opt[0].start < n.mand[0].start else "", n.start) for k in split_keys(n.arg())]
            elif name == "lstinputlisting" and n.mand:
                f.others.append((n.arg().strip(), n.start))
        elif isinstance(n, Env):
            if n.name in FLOATS:
                cap = next((m for m in _in(n) if isinstance(m, Macro) and m.name in ("caption", "captionof") and m.mand), None)
                lab = next((m for m in _in(n) if isinstance(m, Macro) and m.name == "label" and m.mand), None)
                kind = "table" if "table" in n.name else "algorithm" if "algorithm" in n.name else "figure"
                title = " ".join(to_plain(cap.mand[-1].children).split()) if cap else "(no caption)"
                flat.append(OutlineItem(9, title, n.start, kind, lab.arg() if lab else ""))
            elif n.name in specs.MATH_ENVS and not n.name.endswith("*") and n.name not in ("displaymath", "math"):
                lab = next((m for m in _in(n) if isinstance(m, Macro) and m.name == "label" and m.mand), None)
                if lab:
                    flat.append(OutlineItem(9, lab.arg(), n.start, "equation", lab.arg()))
    stack: list[OutlineItem] = []
    for it in flat:
        while stack and stack[-1].level >= it.level:
            stack.pop()
        (stack[-1].children if stack else f.outline).append(it)
        if it.level < 9:
            stack.append(it)
    return f


def _in(n):
    return (x for x in n.walk())


_WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")
_SKIP_ARGS = {"label", "ref", "eqref", "cite", "includegraphics", "input", "include", "bibliography", "bibliographystyle", "usepackage",
              "documentclass", "vspace", "hspace", "pagestyle", "setlength", "url", "autoref", "cref", "Cref", "pageref", "graphicspath",
              "definecolor", "color", "hypersetup", "lstset"} | specs.CITE


def words(doc: Document, within: tuple[int, int] | None = None) -> list[str]:
    """Words a reader sees, in order, without math or keys."""
    out: list[str] = []
    a, b = within or (0, len(doc.text))
    stack = list(reversed(doc.children))
    while stack:
        n = stack.pop()
        if n.end <= a or n.start >= b:
            continue
        if isinstance(n, Text):
            out += _WORD.findall(n.src)
        elif isinstance(n, (Math, Verb)):
            continue
        elif isinstance(n, Macro):
            if n.name not in _SKIP_ARGS:
                stack.extend(reversed([x for x in n.args if x.spec == "m"]))
        elif isinstance(n, Env):
            if n.name in specs.MATH_ENVS or n.name in specs.VERBATIM or n.name in ("tikzpicture", "axis"):
                continue
            skip = {id(x) for x in n.args}
            stack.extend(reversed([c for c in n.children if id(c) not in skip]))
        else:
            stack.extend(reversed(n.children))
    return out
