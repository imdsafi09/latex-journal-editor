"""What the ribbon does to the source.

Every operation takes the parsed document and a selection and returns the edits
to make, the selection afterwards, and warnings (for instance when a journal
class controls the setting). Nothing here touches files or the screen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import specs
from .edits import Edit, map_pos
from .parser import Arg, Document, Env, Macro

JOURNAL = {
    "IEEEtran": "IEEE", "ieeeaccess": "IEEE Access", "elsarticle": "Elsevier", "cas-sc": "Elsevier CAS", "cas-dc": "Elsevier CAS", "sn-jnl": "Springer Nature", "llncs": "Springer LNCS",
    "svjour3": "Springer", "acmart": "ACM", "revtex4-2": "APS/AIP", "revtex4-1": "APS/AIP", "interact": "Taylor & Francis", "mdpi": "MDPI", "Definitions/mdpi": "MDPI",
    "oup-authoring-template": "Oxford University Press", "WileyNJDv5": "Wiley", "USG": "Wiley",
}
CONTROLLED = {
    "margins": "page margins", "columns": "the number of columns", "font": "the text font", "linespacing": "line spacing", "header": "headers and footers", "pagesize": "the paper size",
    "indent": "paragraph indents", "fontsize": "the main font size", "caption": "the look of captions", "heading": "the look of headings",
}
INLINE = {"bold": "textbf", "italic": "textit", "emph": "emph", "underline": "underline", "smallcaps": "textsc", "typewriter": "texttt", "sans": "textsf", "roman": "textrm",
          "strike": "sout", "superscript": "textsuperscript", "subscript": "textsubscript"}
MATH_INLINE = {"bold": "boldsymbol", "italic": "mathit", "roman": "mathrm", "sans": "mathsf", "typewriter": "mathtt", "emph": "mathit"}
SAME = {"textit": {"textit", "emph"}, "emph": {"emph", "textit"}}
SIZES = ["tiny", "scriptsize", "footnotesize", "small", "normalsize", "large", "Large", "LARGE", "huge", "Huge"]
ALIGN = {"left": "flushleft", "center": "center", "right": "flushright"}
NEEDS = {"sout": ("ulem", "normalem"), "hl": ("soul", ""), "textcolor": ("xcolor", ""), "href": ("hyperref", ""), "url": ("url", ""), "eqref": ("amsmath", ""),
         "autoref": ("hyperref", ""), "cref": ("cleveref", ""), "Cref": ("cleveref", ""), "includegraphics": ("graphicx", ""), "citep": ("natbib", ""), "citet": ("natbib", "")}
HEADINGS = ["section", "subsection", "subsubsection", "paragraph", "subparagraph"]
CLASS_LOADS = {"elsarticle": {"natbib", "graphicx"}, "cas-sc": {"natbib", "graphicx", "hyperref", "xcolor", "booktabs", "amsmath"}, "cas-dc": {"natbib", "graphicx", "hyperref", "xcolor", "booktabs", "amsmath"},
               "acmart": {"natbib", "graphicx", "hyperref", "xcolor", "booktabs", "amsmath", "amssymb", "caption"}, "revtex4-2": {"natbib"}}


@dataclass
class Change:
    edits: list[Edit] = field(default_factory=list)
    select: tuple[int, int] | None = None  # in the new text
    warnings: list[str] = field(default_factory=list)
    refused: str = ""


@dataclass
class Where:
    cls: str = ""
    preamble: bool = False
    math: bool = False
    verbatim: bool = False
    comment: bool = False
    envs: list[str] = field(default_factory=list)  # outermost first
    macros: list[Macro] = field(default_factory=list)  # innermost first
    env_nodes: list[Env] = field(default_factory=list)  # innermost first
    section: str = ""

    @property
    def floating(self) -> bool:
        return any(e.rstrip("*") in ("figure", "table") for e in self.envs)

    @property
    def tabular(self) -> bool:
        return any(e.startswith("tabular") or e == "longtable" for e in self.envs)


def where(doc: Document, pos: int) -> Where:
    w = Where(cls=doc_class(doc))
    d = doc.document
    w.preamble = bool(d and pos < d.body_start)
    n = doc.node_at(pos)
    if n is not None and n.start == pos and pos > 0 and (p := doc.node_at(pos - 1)) is not None and p.end > pos:
        n = p
    chain = [n, *n.ancestors()] if n is not None else []
    text_inside_math = False
    for x in chain:
        inside = x.start < pos < x.end
        if x.kind == "verb" and inside:
            w.verbatim = True
        elif x.kind == "comment" and inside:
            w.comment = True
        elif x.kind == "math" and x.inner_start <= pos <= x.inner_end:
            w.math = w.math or not text_inside_math
        elif isinstance(x, Macro):
            if x.name in specs.TEXT_ARGS and inside:
                text_inside_math = True
            if any(a.inner_start <= pos <= a.inner_end for a in x.args if a.spec in "mo"):
                w.macros.append(x)
        elif isinstance(x, Env) and x.body_start <= pos <= x.body_end:
            if x.name in specs.MATH_ENVS:
                w.math = w.math or not text_inside_math
            if x.name in specs.VERBATIM:
                w.verbatim = True
            w.envs.insert(0, x.name)
            w.env_nodes.append(x)
    best = -1
    for m in doc.macros(*specs.SECTIONS):
        if best < m.start <= pos:
            best, w.section = m.start, m.name
            if m.start <= pos <= m.end:
                w.section = "=" + m.name  # the cursor is in the heading itself
    return w


def doc_class(doc: Document) -> str:
    m = doc.macro("documentclass")
    return m.arg().strip() if m else ""


def class_options(doc: Document) -> list[str]:
    m = doc.macro("documentclass")
    return [x.strip() for x in m.opt[0].inner.split(",") if x.strip()] if m and m.opt else []


def controlled(cls: str, what: str) -> str:
    """The warning for a setting that belongs to the journal class, or ''."""
    if cls in JOURNAL and what in CONTROLLED:
        return f"The {JOURNAL[cls]} class ({cls}) sets {CONTROLLED[what]}. Changing it breaks the journal format and can lead to a rejected submission."
    return ""


# -- preamble ---------------------------------------------------------------------
def packages(doc: Document) -> dict[str, Macro]:
    out = {}
    for m in doc.macros("usepackage", "RequirePackage"):
        for k in m.arg().split(","):
            out.setdefault(k.strip(), m)
    return out


WANTED: list[tuple[str, str]] = []  # packages that an included file needs; the caller adds them to the main file


def ensure_package(doc: Document, name: str, options: str = "") -> list[Edit]:
    if doc.document is None and not doc.macro("documentclass"):
        WANTED.append((name, options))
        return []
    if doc.document is None or name in packages(doc) or name in CLASS_LOADS.get(doc_class(doc), ()):
        return []
    have = packages(doc)
    if name == "hyperref" and "cleveref" in have:
        at = have["cleveref"].start
        return [Edit(at, at, f"\\usepackage{{{name}}}\n", "package")]
    line = f"\\usepackage{f'[{options}]' if options else ''}{{{name}}}"
    late = [m.start for n, m in have.items() if n in ("hyperref", "cleveref")]
    if late and name not in ("cleveref", "glossaries"):  # hyperref stays last
        at = min(late)
        at = doc.text.rfind("\n", 0, at) + 1
        return [Edit(at, at, line + "\n", "package")]
    ms = [m.end for m in have.values()]
    if ms:
        at = max(ms)
        return [Edit(at, at, "\n" + line, "package")]
    c = doc.macro("documentclass")
    if c:
        return [Edit(c.end, c.end, "\n" + line, "package")]
    return []


def preamble_line(doc: Document, pattern: str, line: str) -> list[Edit]:
    """Replace the preamble line that matches, or add one before \\begin{document}."""
    d = doc.document
    if not d:
        return []
    m = re.search(r"^[ \t]*(?!%)" + pattern + r"[^\n]*$", doc.text[: d.start], re.M)
    if m:
        return [Edit(m.start(), m.end(), line)] if line else [Edit(m.start(), min(m.end() + 1, d.start), "")]
    return [Edit(d.start, d.start, line + "\n")] if line else []


def set_class_option(doc: Document, add: str = "", remove: tuple[str, ...] = ()) -> list[Edit]:
    m = doc.macro("documentclass")
    if not m:
        return []
    opts = [o for o in class_options(doc) if o not in remove and o != add] + ([add] if add else [])
    new = f"[{','.join(opts)}]" if opts else ""
    if m.opt and m.opt[0].start < m.mand[0].start:
        o = m.opt[0]
        return [Edit(o.start, o.end, new)] if doc.text[o.start : o.end] != new else []
    return [Edit(m.mand[0].start, m.mand[0].start, new)] if new else []


# -- inline formatting ----------------------------------------------------------------
def _trim(t: str, a: int, b: int) -> tuple[int, int]:
    while a < b and t[a].isspace():
        a += 1
    while b > a and t[b - 1].isspace():
        b -= 1
    return a, b


def _balanced(s: str) -> bool:
    d = 0
    for m in re.finditer(r"\\.|[{}]", s, re.S):
        d += {"{": 1, "}": -1}.get(m[0], 0)
        if d < 0:
            return False
    return d == 0 and len(re.findall(r"\\begin\s*\{", s)) == len(re.findall(r"\\end\s*\{", s))


_TOKEN = re.compile(r"\\(?:begin|end)\s*\{[^{}\n]*\}|\\[A-Za-z@]+\*?|\\.")
_KEYS = {"label", "input", "include", "subfile", "includegraphics", "bibliography", "bibliographystyle", "usepackage", "documentclass", "url", "graphicspath", "hypersetup"} | specs.REF | specs.CITE


def token_at(t: str, p: int) -> tuple[int, int] | None:
    """The command name, or the whole \\begin{...} or \\end{...}, that a position cuts through."""
    i = t.rfind("\n", 0, p) + 1
    for m in _TOKEN.finditer(t, i):
        if m.start() >= p:
            return None
        if p < m.end():
            return m.span()
    return None


def snap(doc: Document, a: int, b: int) -> tuple[int, int]:
    """A place where text can be inserted, or a selection that holds whole commands."""
    x, y = token_at(doc.text, a), token_at(doc.text, b)
    if a == b:
        p = a if x is None else x[0] if doc.text[x[1] : x[1] + 1] in ("{", "[") else x[1]  # not between a command and its arguments
        return p, p
    return x[0] if x else a, y[1] if y else b


def key_at(doc: Document, a: int, b: int) -> bool:
    """Inside a name that is not printed: a label, a citation key, a file name."""
    return any(m.name in _KEYS and any(g.start < b and a < g.end and not (m.start >= a and m.end <= b) for g in m.args) for m in where(doc, a).macros + where(doc, b).macros)


def _find_wrap(doc: Document, a: int, b: int, names: set[str]) -> Macro | None:
    """The \\textbf{..} that the selection sits in or covers exactly."""
    for m in where(doc, a).macros + ([x for x in [doc.node_at(a)] if isinstance(x, Macro)]):
        if m.name in names and m.mand:
            g = m.mand[-1]
            if g.inner_start <= a and b <= g.inner_end or (a, b) == (m.start, m.end):
                return m
    return None


def inline(doc: Document, a: int, b: int, cmd: str, first_arg: str = "") -> Change:
    """Put a command around the selection, or take it away again."""
    t = doc.text
    a, b = _trim(t, *snap(doc, a, b))
    if key_at(doc, a, b):
        return Change(refused="This is a name that LaTeX uses, not text. It cannot be formatted.")
    if re.search(r"\\(?:begin|end)\s*\{document\}", t[a:b]):
        return Change(refused="The selection reaches outside the document text.")
    w = where(doc, a)
    if w.verbatim or w.comment:
        return Change(refused="The cursor is in verbatim text or a comment, where commands have no effect.")
    if w.preamble:
        return Change(refused="Text formatting only works inside the document, not in the preamble.")
    if w.math:
        rev = {v: k for k, v in INLINE.items()}
        cmd = MATH_INLINE.get(rev.get(cmd, ""), cmd)
        if cmd.startswith("text") and cmd != "textcolor":
            return Change(refused="This format does not work inside math.")
    names = SAME.get(cmd, {cmd})
    if not first_arg and (m := _find_wrap(doc, a, b, names)):
        g: Arg = m.mand[-1]
        if (a, b) in ((g.inner_start, g.inner_end), (m.start, m.end)) or a == b:
            inner = g.inner
            return Change([Edit(m.start, m.end, inner)], (m.start + max(0, a - g.inner_start), m.start + max(0, min(b, g.inner_end) - g.inner_start)))
        # Part of a formatted run: close before it and open again after it
        x, y = t[g.inner_start : a], t[b : g.inner_end]
        left = f"\\{m.name}{{{x}}}" if x.strip() else x
        right = f"\\{m.name}{{{y}}}" if y.strip() else y
        if _balanced(x) and _balanced(y) and _balanced(t[a:b]):
            return Change([Edit(m.start, m.end, left + t[a:b] + right)], (m.start + len(left), m.start + len(left) + b - a))
    if first_arg and (m := _find_wrap(doc, a, b, {cmd})) and len(m.mand) >= 2 and ((a, b) == (m.mand[-1].inner_start, m.mand[-1].inner_end) or a == b):
        g = m.mand[0]
        return Change([Edit(g.inner_start, g.inner_end, first_arg)], None)
    pre = f"\\{cmd}" + (f"{{{first_arg}}}" if first_arg else "") + "{"
    edits: list[Edit] = []
    if cmd in NEEDS:
        edits += ensure_package(doc, *NEEDS[cmd])
    elif cmd in ("boldsymbol",):
        edits += ensure_package(doc, "amsmath")
    if a == b:
        if (m2 := _word_at(t, a)) and not w.math:
            a, b = m2
        else:
            es = [*edits, Edit(a, a, pre + "}")]
            p = map_pos(a, edits) + len(pre)
            return Change(es, (p, p))
    parts = _segments(t, a, b)
    bad = [p for p in parts if not _balanced(t[p[0] : p[1]])]
    if bad:
        return Change(refused="The selection cuts through a command or an environment. Select whole words or whole commands.")
    for x, y in parts:
        edits.append(Edit(x, y, pre + t[x:y] + "}"))
    lo = map_pos(parts[0][0], [e for e in edits if e.end <= parts[0][0]])
    if len(parts) == 1:
        return Change(edits, (lo + len(pre), lo + len(pre) + parts[0][1] - parts[0][0]))
    end = parts[-1][1]
    return Change(edits, (lo, end + sum(len(e.text) - (e.end - e.start) for e in edits)))


def _word_at(t: str, p: int) -> tuple[int, int] | None:
    a = b = p
    while a > 0 and (t[a - 1].isalnum()):
        a -= 1
    while b < len(t) and t[b].isalnum():
        b += 1
    if a == b or a > 0 and t[a - 1] == "\\" or p in (a, b) and p == a:
        return None
    return a, b


def _segments(t: str, a: int, b: int) -> list[tuple[int, int]]:
    """A selection over several paragraphs or items, one part each: commands cannot span paragraphs."""
    out, i = [], a
    for m in re.finditer(r"\n[ \t]*\n\s*|\s*\\item(?:\[[^\]]*\])?\s*|\s*&\s*|\s*\\\\\s*", t[a:b]):
        x, y = _trim(t, i, a + m.start())
        if x < y:
            out.append((x, y))
        i = a + m.end()
    x, y = _trim(t, i, b)
    if x < y:
        out.append((x, y))
    return out or [(a, b)]


def style(doc: Document, a: int, b: int, name: str) -> Change:
    return inline(doc, a, b, INLINE[name])


def color(doc: Document, a: int, b: int, rgb: str, highlight: bool = False) -> Change:
    """``rgb`` as RRGGBB."""
    if highlight:
        n = "hl" + rgb.upper()
        c = inline(doc, a, b, "hl")
        if c.refused or not any(e.text.startswith("\\hl{") for e in c.edits):
            return c
        e = [*ensure_package(doc, "xcolor")]
        d = doc.document
        if d and f"\\definecolor{{{n}}}" not in doc.text:
            e.append(Edit(d.start, d.start, f"\\definecolor{{{n}}}{{HTML}}{{{rgb.upper()}}}\n"))
        out = [Edit(x.start, x.end, f"{{\\sethlcolor{{{n}}}{x.text}}}") if x.text.startswith("\\hl{") else x for x in c.edits]
        return Change(_merge(e, out), None, c.warnings)
    n = "c" + rgb.upper()
    c = inline(doc, a, b, "textcolor", n)
    d = doc.document
    if not c.refused and d and f"\\definecolor{{{n}}}" not in doc.text:
        extra = Edit(d.start, d.start, f"\\definecolor{{{n}}}{{HTML}}{{{rgb.upper()}}}\n")
        c = Change([*c.edits, extra], (c.select[0] + len(extra.text), c.select[1] + len(extra.text)) if c.select else None, c.warnings)
    return c


def _merge(a: list[Edit], b: list[Edit]) -> list[Edit]:
    """Both lists, joining insertions at the same place and dropping doubles."""
    out: list[Edit] = []
    for e in [*a, *b]:
        if e in out:
            continue
        out.append(e)
    return out


def size(doc: Document, a: int, b: int, name: str) -> Change:
    """Font size for the selection."""
    t = doc.text
    a, b = _trim(t, a, b)
    w = where(doc, a)
    if w.verbatim or w.comment or w.preamble or w.math:
        return Change(refused="The font size can only be changed for text in the document.")
    if a == b:
        return Change(refused="Select the text whose size you want to change.")
    if not _balanced(t[a:b]):
        return Change(refused="The selection cuts through a command or an environment.")
    g = doc.node_at(a)
    for x in ([g, *g.ancestors()] if g else []):
        if x.kind == "group" and (m := re.match(r"\\(" + "|".join(SIZES) + r")(?![A-Za-z])\s?", x.inner)) and (x.start == a or x.inner_start + m.end() == a) and (x.end == b or x.inner_end - len(re.search(r"(\\par)?$", x.inner)[0]) == b):
            body = x.inner[m.end() :]
            if name == "normalsize":
                return Change([Edit(x.start, x.end, re.sub(r"\\par$", "", body))])
            return Change([Edit(x.inner_start, x.inner_start + m.end(), f"\\{name} ")])
    if name == "normalsize":
        return Change()
    par = "\\par" if "\n\n" in t[a:b] or _whole_par(t, a, b) else ""
    pre = f"{{\\{name} "
    return Change([Edit(a, b, f"{pre}{t[a:b]}{par}}}")], (a + len(pre), a + len(pre) + b - a))


def _whole_par(t: str, a: int, b: int) -> bool:
    return bool(re.search(r"(^|\n)[ \t]*\n[ \t]*$|^$", t[:a])) and bool(re.match(r"[ \t]*(\n[ \t]*\n|$)", t[b:]))


# -- blocks -----------------------------------------------------------------------------
def paragraph_span(t: str, a: int, b: int) -> tuple[int, int]:
    """The selection grown to whole paragraphs."""
    stop = r"\n[ \t]*\n|\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\]|\{[^}]*\})*[^\n]*\n|\\(?:sub)*section\*?\{[^\n]*\n|\\item\b"
    lo = 0
    for m in re.finditer(stop, t[:a]):
        lo = m.end()
    m = re.search(r"\n[ \t]*\n|\\(?:begin|end)\{|\\(?:sub)*section\*?\{|\\item\b", t[max(b, lo) :])
    hi = max(b, lo) + m.start() if m else len(t)
    return _trim(t, lo, hi)


def align(doc: Document, a: int, b: int, how: str) -> Change:
    """left, center, right, justify"""
    t = doc.text
    w = where(doc, a)
    if w.preamble or w.verbatim or w.math:
        return Change(refused="Alignment applies to paragraphs, figures and tables in the document.")
    for e in w.env_nodes:
        if e.name in ("figure", "table", "figure*", "table*"):
            have = re.search(r"\\(centering|raggedright|raggedleft)\b[ \t]*\n?", e.body)
            cmd = {"left": "\\raggedright", "center": "\\centering", "right": "\\raggedleft", "justify": ""}[how]
            if have:
                s = e.body_start + have.start()
                return Change([Edit(s, s + have.end() - have.start(), cmd + ("\n" if cmd else ""))])
            return Change([Edit(e.body_start, e.body_start, "\n" + cmd)]) if cmd else Change()
        if e.name in ALIGN.values():
            if how == "justify":
                return Change([Edit(e.start, e.end, e.body.strip("\n"))])
            new = ALIGN[how]
            return Change([Edit(e.start, e.body_start, f"\\begin{{{new}}}"), Edit(e.body_end, e.end, f"\\end{{{new}}}")])
    if how == "justify":
        return Change()
    x, y = paragraph_span(t, a, b)
    if x >= y:
        return Change(refused="There is no paragraph here.")
    if not _balanced(t[x:y]):
        return Change(refused="The selection cuts through an environment.")
    env = ALIGN[how]
    pre = f"\\begin{{{env}}}\n"
    return Change([Edit(x, y, f"{pre}{t[x:y]}\n\\end{{{env}}}")], (x + len(pre), x + len(pre) + y - x))


def make_list(doc: Document, a: int, b: int, kind: str) -> Change:
    """Bullets or numbers on, off, or changed. ``kind``: itemize, enumerate or description."""
    t = doc.text
    w = where(doc, a)
    if w.preamble or w.verbatim or w.math:
        return Change(refused="Lists can only be used in the text.")
    for e in w.env_nodes:
        if e.name in ("itemize", "enumerate", "description"):
            if e.name != kind:
                return Change([Edit(e.start, e.start + len(f"\\begin{{{e.name}}}"), f"\\begin{{{kind}}}"), Edit(e.body_end, e.end, f"\\end{{{kind}}}")])
            if any(isinstance(c, Env) and c.name in ("itemize", "enumerate", "description") for c in e.walk() if c is not e):
                return Change(refused="This list contains another list. Remove the inner list first.")
            items = [re.sub(r"\s*\n\s*", "\n", x).strip() for x in re.split(r"\\item(?![A-Za-z])\s*(?:\[[^\]]*\])?", e.body)]
            return Change([Edit(e.start, e.end, "\n\n".join(x for x in items if x))])
    a2, b2 = _trim(t, a, b)
    if a2 == b2:
        ls = t.rfind("\n", 0, a2) + 1
        le = t.find("\n", a2)
        le = len(t) if le < 0 else le
        if not t[ls:le].strip():
            pre = f"\\begin{{{kind}}}\n  \\item "
            return Change([Edit(a2, a2, f"{pre}\n\\end{{{kind}}}")], (a2 + len(pre),) * 2)
        a2, b2 = paragraph_span(t, a2, b2)
    else:
        a2 = t.rfind("\n", 0, a2) + 1
        b2 = b2 + len(t[b2:].split("\n", 1)[0])
    body = t[a2:b2]
    if not _balanced(body):
        return Change(refused="The selection cuts through a command or an environment.")
    chunks = re.split(r"\n[ \t]*\n\s*", body.strip())
    if len(chunks) == 1 and "\n" in body.strip() and a != b:
        chunks = body.strip().split("\n")
    strip = re.compile(r"^\s*(?:[-*•–]|\(?\d{1,3}[.)])\s+")
    lab = "[] " if kind == "description" else ""
    items = "\n".join(f"  \\item{lab.rstrip()} " + strip.sub("", c.strip()) for c in chunks if c.strip())
    new = f"\\begin{{{kind}}}\n{items}\n\\end{{{kind}}}"
    return Change([Edit(a2, b2, new)], (a2, a2 + len(new)))


def new_item(doc: Document, pos: int) -> Change:
    ls = doc.text.rfind("\n", 0, pos) + 1
    ind = re.match(r"[ \t]*", doc.text[ls:])[0]
    s = f"\n{ind}\\item "
    return Change([Edit(pos, pos, s)], (pos + len(s),) * 2)


def heading(doc: Document, a: int, b: int, level: str) -> Change:
    """Turn the line into a heading of this level; '' turns a heading into text."""
    t = doc.text
    for m in doc.macros(*specs.SECTIONS):
        if m.start <= a <= m.end:
            if not m.mand:
                break
            if level:
                star = "*" if m.star else ""
                return Change([Edit(m.start, m.start + 1 + len(m.name) + len(star), f"\\{level}{star}")])
            return Change([Edit(m.start, m.end, m.arg())])
    if not level:
        return Change()
    w = where(doc, a)
    if w.preamble or w.verbatim or w.math or w.floating or w.tabular:
        return Change(refused="A heading cannot be placed here.")
    ls = t.rfind("\n", 0, a) + 1
    le = t.find("\n", max(a, b))
    le = len(t) if le < 0 else le
    if a != b:
        ls, le = a, b
    s = t[ls:le].strip()
    if "\n\n" in s or not _balanced(s):
        return Change(refused="Select the text of one heading.")
    pre = f"\\{level}{{"
    x, y = _trim(t, ls, le)
    before = "" if not t[:x].rstrip(" \t") or t[:x].rstrip(" \t").endswith("\n") else "\n\n"
    return Change([Edit(x, y, f"{before}{pre}{s}}}")], (x + len(before) + len(pre), x + len(before) + len(pre) + len(s)))


def shift_heading(doc: Document, pos: int, d: int) -> Change:
    for m in doc.macros(*HEADINGS):
        if m.start <= pos <= m.end:
            k = HEADINGS.index(m.name) + d
            if 0 <= k < len(HEADINGS):
                return heading(doc, m.start, m.start, HEADINGS[k])
            return Change()
    return Change(refused="Put the cursor in a heading first.")


# -- insertions ---------------------------------------------------------------------------
def insert(doc: Document, a: int, b: int, text: str, cursor: int | None = None, needs: tuple[str, ...] = (), block: bool = False) -> Change:
    """Insert text; ``block`` puts it on lines of its own."""
    t = doc.text
    w = where(doc, a)
    if w.verbatim:
        return Change(refused="The cursor is in verbatim text.")
    if block and doc.document and w.preamble:
        return Change(refused="This belongs in the document, after \\begin{document}.")
    if block and w.math:
        return Change(refused="Move the cursor out of the formula first.")
    pre = post = ""
    if block:
        if t[:a] and not t[:a].endswith("\n"):
            pre = "\n"
        if not t[b:].startswith("\n"):
            post = "\n"
    edits = [e for p in needs for e in ensure_package(doc, p)]
    at = map_pos(a, edits) + len(pre)
    c = at + (len(text) if cursor is None else cursor)
    return Change([*edits, Edit(a, b, pre + text + post)], (c, c))


def footnote(doc: Document, a: int, b: int) -> Change:
    w = where(doc, a)
    if w.math or w.preamble or w.verbatim:
        return Change(refused="Footnotes can only be placed in the text.")
    if any(m.name in ("caption", *specs.SECTIONS) for m in w.macros):
        return Change(refused="A footnote in a caption or heading causes errors. Put it in the text, or in table notes.")
    c = insert(doc, b, b, "\\footnote{}", 10)
    if w.tabular:
        c.warnings.append("Footnotes inside a tabular are not printed. Use the threeparttable package or a note in the caption.")
    if doc_class(doc) == "IEEEtran":
        c.warnings.append("IEEE discourages footnotes. Consider putting the remark in the text.")
    return c


def cross_ref(doc: Document, pos: int, label: str, cmd: str = "auto") -> Change:
    """A reference in the style the document already uses."""
    if cmd == "auto":
        used = [m.name for m in doc.macros(*specs.REF)]
        k = label.split(":")[0].lower()
        if "cref" in used:
            cmd = "cref"
        elif k in ("eq", "eqn", "equation"):
            cmd = "eqref"
        elif used.count("autoref") > used.count("ref"):
            cmd = "autoref"
        else:
            cmd = "ref"
    text, at = f"\\{cmd}{{{label}}}", pos
    prev = doc.text[max(0, pos - 14) : pos]
    word = {"fig": "Fig.", "tab": "Table", "tbl": "Table", "sec": "Section", "alg": "Algorithm"}.get(label.split(":")[0].lower())
    if cmd == "ref" and word and not re.search(r"(Figs?\.|Figures?|Tables?|Sections?|Sec\.|Algorithms?|and|,)[~\s]*$", prev):
        text = f"{word}~{text}"
    elif cmd == "ref" and re.search(r"[A-Za-z.] $", prev):
        return Change([Edit(pos - 1, pos, "~" + text)], (pos + len(text),) * 2)
    edits = ensure_package(doc, *NEEDS[cmd]) if cmd in NEEDS else []
    p = map_pos(at, edits) + len(text)
    return Change([*edits, Edit(at, at, text)], (p, p))


def cite(doc: Document, pos: int, keys: list[str], cmd: str = "auto") -> Change:
    """Add keys to the citation at the cursor, or insert a new one."""
    n = doc.node_at(pos)
    if n is None or not isinstance(n, Macro) and not any(isinstance(x, Macro) and x.name in specs.CITE for x in n.ancestors()):
        n = doc.node_at(pos - 1) if pos else n
    for x in ([n, *n.ancestors()] if n else []):
        if isinstance(x, Macro) and x.name in specs.CITE and x.mand:
            have = [k.strip() for k in x.arg().split(",") if k.strip()]
            new = have + [k for k in keys if k not in have]
            g = x.mand[-1]
            s = ",".join(new) if ", " not in g.inner else ", ".join(new)
            return Change([Edit(g.inner_start, g.inner_end, s)], (g.inner_start + len(s) + 1,) * 2)
    if where(doc, pos).preamble:
        return Change(refused="Citations belong in the document, not in the preamble.")
    if cmd == "auto":
        used = [m.name for m in doc.macros(*specs.CITE) if m.name != "nocite"]
        cmd = max(set(used), key=used.count) if used else "parencite" if "biblatex" in packages(doc) else "cite"
    t = f"\\{cmd}{{{','.join(keys)}}}"
    if pos and doc.text[pos - 1] == " " and pos > 1 and doc.text[pos - 2] not in ".\n" and cmd != "citet":
        return Change([Edit(pos - 1, pos, "~" + t)], (pos + len(t),) * 2)
    return Change([Edit(pos, pos, t)], (pos + len(t),) * 2)


def next_label(existing: set[str], prefix: str, hint: str = "") -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", hint).encode("ascii", "ignore").decode().lower()
    s = "-".join(re.findall(r"[a-z0-9]+", s)[:4]) or "1"
    base, n = f"{prefix}:{s}", 2
    out = base
    while out in existing:
        out = f"{prefix}:{n}" if s.isdigit() else f"{base}-{n}"
        n += 1
    return out


def figure(files: list[str], *, width: str = "\\linewidth", caption: str = "", label: str = "", placement: str = "tb", star: bool = False, sub: list[tuple[str, str]] | None = None,
           per_row: int = 2, caption_above: bool = False, sub_pkg: str = "subcaption") -> tuple[str, tuple[str, ...]]:
    """Source for a figure and the packages it needs. ``sub`` gives (caption, label) for each image."""
    env = "figure*" if star else "figure"
    o = [f"\\begin{{{env}}}" + (f"[{placement}]" if placement else ""), "  \\centering"]
    cap = [f"  \\caption{{{caption}}}"] + ([f"  \\label{{{label}}}"] if label else [])
    if caption_above:
        o += cap
    if sub is None or len(files) == 1:
        o.append(f"  \\includegraphics[width={width}]{{{files[0]}}}")
        pk: tuple[str, ...] = ("graphicx",)
    elif sub_pkg == "subfig":
        w = f"{0.96 / per_row:.2f}\\linewidth"
        for i, f in enumerate(files):
            c, l = sub[i] if i < len(sub) else ("", "")
            o.append(f"  \\subfloat[{c}]{{\\includegraphics[width={w}]{{{f}}}" + (f"\\label{{{l}}}" if l else "") + "}" + ("" if (i + 1) % per_row and i < len(files) - 1 else "\\\\" if i < len(files) - 1 else ""))
            if (i + 1) % per_row and i < len(files) - 1:
                o.append("  \\hfill")
        pk = ("graphicx", "subfig")
    else:
        w = f"{0.96 / per_row:.2f}\\linewidth"
        for i, f in enumerate(files):
            c, l = sub[i] if i < len(sub) else ("", "")
            o += [f"  \\begin{{subfigure}}[t]{{{w}}}", "    \\centering", f"    \\includegraphics[width=\\linewidth]{{{f}}}", f"    \\caption{{{c}}}"]
            if l:
                o.append(f"    \\label{{{l}}}")
            o.append("  \\end{subfigure}" + ("\\hfill" if (i + 1) % per_row and i < len(files) - 1 else ""))
            if not (i + 1) % per_row and i < len(files) - 1:
                o.append("\n  \\medskip")
        pk = ("graphicx", "subcaption")
    if not caption_above:
        o += cap
    return "\n".join([*o, f"\\end{{{env}}}"]).replace("\n\n", "\n"), pk


# -- page layout ---------------------------------------------------------------------------
def _with_warning(doc: Document, what: str, edits: list[Edit]) -> Change:
    w = controlled(doc_class(doc), what)
    return Change(edits, None, [w] if w else [])


def margins(doc: Document, top: str, bottom: str, left: str, right: str, paper: str = "") -> Change:
    opts = ",".join(x for x in (paper, f"top={top}", f"bottom={bottom}", f"left={left}", f"right={right}") if x)
    p = packages(doc).get("geometry")
    if p is not None and p.arg().strip() == "geometry":
        es = [Edit(p.start, p.end, f"\\usepackage[{opts}]{{geometry}}")]
    else:
        es = ensure_package(doc, "geometry", opts)
    return _with_warning(doc, "margins", es)


def columns(doc: Document, n: int) -> Change:
    cls = doc_class(doc)
    if cls in ("cas-sc", "cas-dc"):
        return Change(refused="Elsevier CAS uses a separate class for each layout. Convert to the other CAS template instead (Journal Templates tab).")
    if cls == "elsarticle":
        es = set_class_option(doc, "5p" if n == 2 else "", ("twocolumn", "5p", "3p", "1p"))
        if n == 2:
            es = set_class_option(doc, "twocolumn", ("5p", "3p", "1p", "preprint", "review"))
            es = [Edit(e.start, e.end, e.text.replace("twocolumn", "final,5p,twocolumn").replace("final,final", "final")) for e in es]
    else:
        es = set_class_option(doc, "twocolumn" if n == 2 else "onecolumn", ("onecolumn", "twocolumn"))
    return _with_warning(doc, "columns", es)


def line_spacing(doc: Document, factor: float) -> Change:
    cls = doc_class(doc)
    if cls == "IEEEtran":
        es = preamble_line(doc, r"\\(?:renewcommand\{?\\baselinestretch|linespread)", "" if factor == 1 else f"\\renewcommand{{\\baselinestretch}}{{{factor:g}}}")
    else:
        es = [] if factor == 1 else ensure_package(doc, "setspace")
        line = "" if factor == 1 else f"\\setstretch{{{factor:g}}}"
        es += preamble_line(doc, r"\\(?:setstretch|onehalfspacing|doublespacing|singlespacing|linespread)", line)
    return _with_warning(doc, "linespacing", es)


def paragraphs(doc: Document, indent: str, skip: str) -> Change:
    es = preamble_line(doc, r"\\setlength\{?\\parindent", f"\\setlength{{\\parindent}}{{{indent}}}")
    es += preamble_line(doc, r"\\setlength\{?\\parskip", f"\\setlength{{\\parskip}}{{{skip}}}")
    return _with_warning(doc, "indent", es)


def font_family(doc: Document, pkg: str) -> Change:
    """Main text font. '' = the class default."""
    known = {"newtxtext", "newpxtext", "lmodern", "libertine", "helvet", "mathptmx", "times", "palatino", "charter", "kpfonts", "stix2", "libertinus", "newtxmath", "newpxmath"}
    es = [Edit(m.start, min(m.end + (doc.text[m.end : m.end + 1] == "\n"), len(doc.text)), "") for n, m in packages(doc).items() if n in known and n != pkg and m.arg().strip() == n]
    es += preamble_line(doc, r"\\renewcommand\{?\\familydefault", "\\renewcommand{\\familydefault}{\\sfdefault}" if pkg == "helvet" else "") if pkg == "helvet" or "\\familydefault" in doc.text else []
    if pkg:
        drop = {e.start for e in es}
        add = ensure_package(doc, pkg)
        if add and any(e.end == add[0].start or e.start <= add[0].start <= e.end for e in es if e.text == ""):
            k = next(e for e in es if e.text == "" and e.start <= add[0].start <= e.end)
            es.remove(k)
            es.append(Edit(k.start, k.end, f"\\usepackage{{{pkg}}}\n"))
        else:
            es += [e for e in add if e.start not in drop]
    return _with_warning(doc, "font", es)


def main_size(doc: Document, pt: str) -> Change:
    return _with_warning(doc, "fontsize", set_class_option(doc, pt, ("9pt", "10pt", "11pt", "12pt", "8pt")))


def header_footer(doc: Document, head: tuple[str, str, str], foot: tuple[str, str, str]) -> Change:
    d = doc.document
    if not d:
        return Change(refused="The file has no \\begin{document}.")
    block = ["\\pagestyle{fancy}", "\\fancyhf{}"]
    block += [f"\\fancyhead[{p}]{{{t}}}" for p, t in zip("LCR", head, strict=True) if t]
    block += [f"\\fancyfoot[{p}]{{{t}}}" for p, t in zip("LCR", foot, strict=True) if t]
    m = re.search(r"\\pagestyle\{fancy\}\s*\\fancyhf\{\}(?:\s*\\fancy(?:head|foot)\[\w+\]\{(?:[^{}]|\{[^{}]*\})*\})*[ \t]*\n?", doc.text[: d.start])
    es = ensure_package(doc, "fancyhdr")
    s = "\n".join(block) + "\n"
    es.append(Edit(m.start(), m.end(), s) if m else Edit(d.start, d.start, s))
    return _with_warning(doc, "header", es)


def apply_change(text: str, c: Change) -> str:
    from .edits import apply

    return apply(text, c.edits)

