"""Compares a manuscript before and after conversion.

This module does not use the reader, the writers or the transforms. It parses
both projects again and compares what a reader of the paper would see.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ..biblio.bibtex import parse_bib
from ..core.fsutil import sha256
from ..latex import specs
from ..latex.edits import Edit, apply
from ..latex.parser import Document, Env, Macro, Math, Text, Verb, parse
from ..latex.structure import split_keys
from ..project.model import Project

_WORD = re.compile(r"[^\W\d_]+")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass
class Check:
    name: str
    ok: bool
    before: int
    after: int
    missing: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    note: str = ""
    saved: list[str] = field(default_factory=list)  # now in the extras folder
    left_out: list[str] = field(default_factory=list)  # front matter of the old journal, listed in the report

    @property
    def result(self) -> str:
        return "review" if not self.ok else "explained" if self.saved or self.left_out else "same"


@dataclass
class IntegrityReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def get(self, name: str) -> Check:
        return next(c for c in self.checks if c.name == name)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "checks": [{**c.__dict__, "result": c.result} for c in self.checks]}


@dataclass
class Content:
    words: list[str] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    math: list[str] = field(default_factory=list)
    cites: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)  # hashes
    tables: list[list[str]] = field(default_factory=list)
    code: list[str] = field(default_factory=list)
    captions: int = 0
    footnotes: int = 0
    macros: dict[str, str] = field(default_factory=dict)
    bib: dict[str, tuple] = field(default_factory=dict)
    sections: list[str] = field(default_factory=list)
    parts: list[tuple[str, list[str]]] = field(default_factory=list)  # title and words of the abstract and of each section


@dataclass
class _Start:
    """Marks where a section begins (or, without a title, where text outside the sections begins)."""

    title: str | None


def _full(proj: Project) -> str:
    """The whole text with every input file expanded."""
    seen: list[Path] = []

    def go(p: Path) -> str:
        if p in seen or len(seen) > 3000:
            return ""
        seen.append(p)
        d = proj.parsed(p)[0]
        es = []
        for m in d.macros("input", "include", "subfile"):
            if m.mand and (q := proj.resolve_tex(m.arg().strip().strip('"'), p.parent)):
                es.append(Edit(m.start, m.end, go(q)))
        return apply(d.text, es)

    return go(proj.main) if proj.main else ""


def norm_math(s: str) -> str:
    s = re.sub(r"(?<!\\)%[^\n]*\n?", "", s)
    s = re.sub(r"\\label\s*\{[^{}]*\}", "", s)
    return re.sub(r"\s+", "", s)


_SKIP = specs.CITE | specs.REF | {
    "label", "includegraphics", "input", "include", "bibliography", "bibliographystyle", "usepackage", "documentclass", "vspace", "hspace", "pagestyle", "setlength", "graphicspath",
    "definecolor", "color", "hypersetup", "url", "journal", "markboth", "ead", "email", "orcid", "corref", "fnref", "tnoteref", "cormark", "fnmark", "resizebox", "rule", "cmidrule",
    "shorttitle", "shortauthors", "titlerunning", "authorrunning", "SI", "si", "num", "qty", "addbibresource", "captionsetup", "inst", "setcounter", "AuthorNames",
}


def content(proj: Project) -> Content:
    text = _full(proj)
    doc = parse(text)
    c = Content()
    root = doc.document
    nodes = root.children if root else doc.children
    stack = [(n, False) for n in reversed(nodes)]
    part: list[str] | None = None  # the section that is being read

    def words(s: str) -> None:
        w = _WORD.findall(s)
        c.words.extend(w)
        if part is not None:
            part.extend(w)

    while stack:
        n, in_table = stack.pop()
        if isinstance(n, _Start):
            part = [] if n.title is not None else None
            if part is not None:
                c.parts.append((n.title, part))
        elif isinstance(n, Text):
            words(n.src)
            c.numbers += _NUM.findall(n.src)
        elif isinstance(n, Math):
            c.math.append(norm_math(n.inner))
        elif isinstance(n, Verb):
            c.code.append(re.sub(r"\s+", " ", n.src))
        elif isinstance(n, Macro):
            if n.name in specs.CITE and n.mand:
                c.cites += split_keys(n.arg())
                for o in n.opt:
                    stack.append((o, in_table))
                continue
            if n.name == "label":
                c.labels.append(n.arg().strip())
            elif n.name in specs.REF:
                c.refs += split_keys(n.arg())
            elif n.name == "includegraphics" and n.mand:
                p = proj.resolve_image(n.arg().strip().strip('"'), proj.main.parent)
                c.images.append(sha256(p) if p else f"missing:{Path(n.arg()).name}")
            elif n.name in ("SI", "si", "num", "qty"):
                c.numbers += _NUM.findall(n.src)
                c.math.append(norm_math(n.src))
            elif n.name in ("caption", "captionof"):
                c.captions += 1
            elif n.name == "footnote":
                c.footnotes += 1
            elif n.name == "subfloat" and n.opt:
                c.captions += 1
                stack.append((n.opt[-1], in_table))
            elif n.name in specs.SECTIONS and n.mand:
                c.sections.append(" ".join(_WORD.findall(n.mand[-1].inner)))
                part = None  # the title itself is not part of the text: "Acknowledgment" can become a command
                stack.append((_Start(c.sections[-1]), in_table))
            elif n.name in ("bibliography", "printbibliography", "bio"):
                part = None
            if n.name == "IEEEPARstart" and len(n.mand) == 2:
                words(n.arg(0) + n.arg(1))
                continue
            if n.name in _SKIP:
                continue
            stack.extend((a, in_table) for a in reversed(n.args) if a.spec == "m")
        elif isinstance(n, Env):
            if n.name in specs.MATH_ENVS:
                c.math.append(norm_math(n.body))
                for x in n.walk():
                    if isinstance(x, Macro) and x.name == "label":
                        c.labels.append(x.arg().strip())
                    elif isinstance(x, Macro) and x.name in specs.REF:
                        c.refs += split_keys(x.arg())
                    elif isinstance(x, Macro) and x.name in specs.CITE:
                        c.cites += split_keys(x.arg())
                continue
            if n.name in specs.VERBATIM:
                c.code.append(re.sub(r"\s+", " ", n.body))
                continue
            if n.name in ("tikzpicture", "axis"):
                c.code.append(re.sub(r"\s+", " ", n.body))
                continue
            if n.name in ("tabular", "tabularx", "tabular*", "longtable", "tabulary") and not in_table:
                c.tables.append([re.sub(r"\s+", "", x) for x in re.split(r"(?<!\\)&|\\\\", n.body)])
            if n.name in ("thebibliography", "IEEEbiography", "IEEEbiographynophoto", "appendices"):
                part = None
            if n.name == "abstract":
                part = None
                stack.append((_Start(None), in_table))
            skip = {id(a) for a in n.args}
            tab = in_table or n.name.startswith("tabular") or n.name == "longtable"
            stack.extend((x, tab) for x in reversed(n.children) if id(x) not in skip)
            if n.name == "abstract":
                stack.append((_Start("Abstract"), in_table))
        else:
            stack.extend((x, in_table) for x in reversed(n.children))
    for name, d in doc.defs.items():
        c.macros[name] = re.sub(r"\s+", "", d.body)
    for b in proj.bib_files():
        for e in parse_bib(proj.text(b)).entries:
            c.bib[e.key] = (e.type.lower(), tuple(sorted((k.lower(), re.sub(r"\s+", " ", v)) for k, v in e.fields.items())))
    return c


def _multi(name: str, a: list[str], b: list[str], allow_missing: Counter, allow_added: Counter, saved: Counter = Counter(), note: str = "") -> Check:
    ca, cb = Counter(a), Counter(b)
    miss = ca - cb - allow_missing
    extra = cb - ca - allow_added
    ck = Check(name, not miss and not extra, len(a), len(b), list(miss.elements())[:60], list(extra.elements())[:60], note)
    gone = ca - cb
    ck.saved = list((gone & saved).elements())
    ck.left_out = list((gone - saved - miss).elements())
    says = [f"{len(ck.saved)} moved to the extras folder"] if ck.saved else []
    if ck.left_out:
        says.append(f"{len(ck.left_out)} come from the old title page, whose wording changes with the class: {', '.join(ck.left_out[:40])}" + (" ..." if len(ck.left_out) > 40 else ""))
    ck.note = ". ".join(x for x in (note, *says) if x)
    return ck


def _parts(a: Content, b: Content) -> Check:
    """Each section must be in the result word for word and in the same order. Nothing is excused here."""
    hay = " ".join(b.words) + " "
    ps = [(t, w) for t, w in a.parts if w]
    miss = []
    for t, w in ps:
        if f" {' '.join(w)} " not in f" {hay}":
            sm = difflib.SequenceMatcher(None, w, next((x for y, x in b.parts if y == t), b.words), autojunk=False)
            diff = [" ".join(w[i:j]) for op, i, j, _, _ in sm.get_opcodes() if op in ("delete", "replace")]
            miss.append(f"{t}: {'; '.join(diff)[:300] or 'words were added inside the text'}")
    return Check("Text of each section, word for word", not miss, len(ps), len(ps) - len(miss), miss)


def _seq(name: str, a: list[str], b: list[str]) -> Check:
    """Order matters; moved blocks (appendix, declarations) are allowed only if nothing is lost."""
    ca, cb = Counter(a), Counter(b)
    miss, extra = ca - cb, cb - ca
    note = "" if a == b or miss or extra else "Same items; the order changed because parts of the paper moved"
    return Check(name, not miss and not extra, len(a), len(b), list(miss.elements())[:60], list(extra.elements())[:60], note)


def compare(before: Project, after: Project, *, title: str = "", authors: list[str] = (), dropped: list[str] = (), added: list[str] = (), extras: list[str] = ()) -> IntegrityReport:
    """``dropped``: text that was left out on purpose and reported. ``added``: text the new
    class needs, such as "Corresponding author". ``extras``: parts saved to separate files."""
    a, b = content(before), content(after)
    r = IntegrityReport()

    def tally(xs: list[str], rx: re.Pattern) -> Counter:
        c: Counter = Counter()
        for x in xs:
            d = parse(x)
            fake = [n for n in d.children]
            st = list(reversed(fake))
            while st:
                n = st.pop()
                if isinstance(n, Text):
                    c.update(rx.findall(n.src))
                elif isinstance(n, Macro):
                    if n.name in ("SI", "num"):
                        c.update(rx.findall(n.src))
                    elif n.name not in _SKIP:
                        st.extend(reversed([z for z in n.args if z.spec == "m"]))
                elif not isinstance(n, (Math, Verb)):
                    st.extend(reversed(n.children))
        return c

    gone = [*dropped, *extras]
    r.checks.append(_multi("Words", a.words, b.words, tally(gone, _WORD), tally(list(added), _WORD), tally(list(extras), _WORD)))
    r.checks.append(_parts(a, b))
    r.checks.append(_multi("Numbers in text and tables", a.numbers, b.numbers, tally(gone, _NUM), tally(list(added), _NUM), tally(list(extras), _NUM)))
    gone_math = Counter(norm_math(m.inner) for x in gone for m in parse(x).walk() if isinstance(m, Math))
    if title or authors:
        # The names are taken from the source, the search runs over the raw result.
        have = set(b.words)  # \\fnm{A} \\sur{B} and initials split a name, so compare its words
        miss = [x for x in (title, *authors) if not set(tally([x], _WORD)) <= have]
        n = len(authors) + bool(title)
        r.checks.append(Check("Title and author names", not miss, n, n - len(miss), miss))
    marks = re.compile(r"\{?\}?\^\{?[\d,*a-z\\]+\}?$|\\ast")
    r.checks.append(_multi("Equations", [m for m in a.math if not marks.match(m)], [m for m in b.math if not marks.match(m)], gone_math, Counter(), gone_math))
    r.checks.append(_seq("Citations", a.cites, b.cites))
    r.checks.append(_seq("Labels", a.labels, b.labels))
    r.checks.append(_seq("Cross-references", a.refs, b.refs))
    gone_img = Counter()
    for x in extras:
        for m in parse(x).macros("includegraphics"):
            p = before.resolve_image(m.arg().strip(), before.main.parent)
            if p:
                gone_img[sha256(p)] += 1
    r.checks.append(_multi("Images (file contents)", a.images, b.images, gone_img, Counter(), gone_img))
    ta, tb = ["|".join(t) for t in a.tables], ["|".join(t) for t in b.tables]
    norm = lambda t: t.replace("\\botrule", "\\bottomrule")
    r.checks.append(_multi("Table cells", [norm(x) for x in ta], [norm(x) for x in tb], Counter(), Counter()))
    r.checks.append(_seq("Code and drawings", a.code, b.code))
    lost = [k for k in a.macros if k not in b.macros]
    changed = [k for k in a.macros if k in b.macros and a.macros[k] != b.macros[k]]
    front = {"BibTeX", "UrlBreaks", "UrlFont"}
    used = _used_names(after)
    r.checks.append(Check("Author macros", not [k for k in lost + changed if k not in front and k in used], len(a.macros), len(b.macros), lost, changed,
                          "Macros that the text does not use may be left out" if lost else ""))
    miss = [k for k in a.bib if k not in b.bib]
    diff = [k for k in a.bib if k in b.bib and a.bib[k] != b.bib[k]]
    r.checks.append(Check("Bibliography entries", not miss and not diff, len(a.bib), len(b.bib), miss, diff))
    r.checks.append(Check("Captions and footnotes", a.captions == b.captions and a.footnotes <= b.footnotes, a.captions + a.footnotes, b.captions + b.footnotes))
    return r


def _used_names(proj: Project) -> set[str]:
    return {m.name for p in proj.tex_files() for m in proj.parsed(p)[0].macros()}


def text_order(a: Document, b: Document) -> float:
    """Similarity of the running text, 0 to 1."""
    from ..latex.structure import words

    return difflib.SequenceMatcher(None, words(a), words(b), autojunk=False).ratio()
