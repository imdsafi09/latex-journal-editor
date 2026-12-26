"""The visual view of a document: a projection of the source.

The source stays the only truth. ``project`` lists blocks; every visible
character knows the piece of source it stands for. Typing and deleting in the
visual view are turned into source edits by ``insert_text``, ``delete`` and
``split``. Whatever is not understood is shown as source, never dropped.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from . import specs
from .edits import Edit
from .format import _balanced
from .parser import _ACC, _SYM, Comment, Document, Env, Group, Macro, Math, Node, Par, Text, Verb, to_plain

BR = "\u2028"
OBJ = "\ufffc"
STYLES = {"textbf": "b", "textit": "i", "emph": "i", "textsl": "i", "underline": "u", "uline": "u", "sout": "s", "texttt": "tt", "textsc": "sc", "textsf": "sf", "textsuperscript": "sup", "textsubscript": "sub",
          "hl": "h:FFF59D", "textrm": "", "textup": "", "textnormal": "", "mbox": "", "textmd": ""}
DECL = {"bfseries": "b", "bf": "b", "itshape": "i", "it": "i", "em": "i", "ttfamily": "tt", "tt": "tt", "scshape": "sc", "sffamily": "sf", **{s: "z:" + s for s in ("tiny", "scriptsize", "footnotesize", "small", "large", "Large", "LARGE", "huge", "Huge")}}
SPECIAL = {"\\": "\\textbackslash{}", "%": "\\%", "&": "\\&", "#": "\\#", "_": "\\_", "{": "\\{", "}": "\\}", "$": "\\$", "~": "\\textasciitilde{}", "^": "\\textasciicircum{}",
           "\u00a0": "~", "“": "``", "”": "''", "‘": "`", "’": "'", "—": "---", "–": "--", "…": "\\ldots{}", BR: "\\\\\n", "\u2029": "\n\n"}
CHARS = {k: v for k, v in _SYM.items() if k not in ("\\", "newline", "par", "and", "-", "/", "LaTeX", "TeX")} | {"textasciicircum": "^", "nobreakspace": "\u00a0", "textquoteright": "’", "textquotedblleft": "“", "textquotedblright": "”", "textmu": "µ", "textdegree": "°", "degree": "°", "lq": "‘", "rq": "’", "sep": "·"}
COLORS = {"red": "FF0000", "blue": "0000FF", "green": "00AA00", "black": "000000", "white": "FFFFFF", "cyan": "00AEEF", "magenta": "EC008C", "yellow": "DDCC00", "gray": "808080", "orange": "FF8000", "purple": "BF0040", "brown": "BF8040", "teal": "008080", "violet": "800080"}
LISTS = {"itemize": "bullet", "enumerate": "number", "description": "term", "compactitem": "bullet", "compactenum": "number", "highlights": "bullet"}
FLOATS = {"figure", "figure*", "table", "table*", "wrapfigure", "sidewaysfigure", "sidewaystable", "wraptable"}
CLEAR = {"document": "", "abstract": "abstract", "frontmatter": "", "keyword": "keywords", "keywords": "keywords", "IEEEkeywords": "keywords", "quote": "quote", "quotation": "quote", "center": "center", "flushleft": "", "flushright": "right",
         "multicols": "", "acks": "", "proof": "proof", "IEEEproof": "proof", "spacing": "", "appendices": "", "landscape": ""}
SILENT = {"maketitle", "IEEEpeerreviewmaketitle", "centering", "noindent", "par", "smallskip", "medskip", "bigskip", "newline", "linebreak", "raggedright", "protect", "IEEEraisesectionheading", "sep", "ignorespaces", "unskip", "balance", "indent", "hfill", "vfill"}


@dataclass
class Atom:
    kind: str  # math, cite, ref, label, note, link, raw, comment, image
    text: str
    start: int
    end: int
    keys: tuple[str, ...] = ()


@dataclass
class Ch:
    c: str
    s: int
    e: int
    style: frozenset = frozenset()
    atom: Atom | None = None
    wraps: tuple[tuple[int, int, int, int], ...] = ()  # (start, inner start, inner end, end) of formats around it


@dataclass
class Seg:
    kind: str  # title, heading, para, item, math, figure, table, raw, chip
    start: int  # the whole block in the source
    end: int
    at: int = 0  # where text goes when the block is empty
    chars: list[Ch] = field(default_factory=list)
    level: int = 0
    role: str = ""  # abstract, keywords, quote, center, theorem name ...
    mark: str = ""  # list marker, heading number
    box: tuple = ()  # identifies the container: blocks can be joined only in the same one
    before: str = ""  # put before typed text: a blank paragraph that is not in the source yet
    after: str = ""
    info: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "".join(c.c for c in self.chars)

    @property
    def editable(self) -> bool:
        return self.kind in ("title", "heading", "para", "item", "raw", "caption")

    def sig(self, src: str) -> tuple:
        """Two blocks with the same signature look the same."""
        return (self.kind, self.level, self.role, self.mark, self.text, tuple(c.style for c in self.chars), tuple((c.atom.kind, c.atom.text) for c in self.chars if c.atom), src[self.start : self.end] if self.kind in ("figure", "table", "math", "chip") else "", self.info.get("number", ""))


class _Inline:
    def __init__(self, doc: Document, labels: dict[str, str], cites: dict[str, str]):
        self.doc, self.labels, self.cites = doc, labels, cites
        self.colors = dict(COLORS)
        for m in doc.macros("definecolor"):
            if len(m.mand) == 3:
                self.colors[m.arg(0)] = _rgb(m.arg(1), m.arg(2), self.colors)

    def run(self, nodes: list[Node], style: frozenset = frozenset(), wraps: tuple = ()) -> list[Ch]:
        out: list[Ch] = []
        i = 0
        while i < len(nodes):
            n = nodes[i]
            i += 1
            if isinstance(n, Text):
                self.text(n.src, n.start, style, wraps, out)
            elif isinstance(n, Math):
                self.atom(out, "math", n.src, n, style, wraps)
            elif isinstance(n, Comment):
                self.atom(out, "comment", n.src.strip("% \n"), n, style, wraps)
            elif isinstance(n, Verb):
                m = re.match(r"\\verb\*?(.)(.*)\1$", n.src, re.S)
                self.atom(out, "raw", m[2] if m else n.src, n, style, wraps)
            elif isinstance(n, Group):
                kids, st = n.children, style
                w = (*wraps, (n.start, n.inner_start, n.inner_end, n.end))
                while kids and isinstance(kids[0], Macro) and (kids[0].name in DECL or kids[0].name in ("color", "sethlcolor")):
                    m = kids[0]
                    st = st | {DECL[m.name] if m.name in DECL else ("c:" if m.name == "color" else "H:") + self.color(m)}
                    kids = kids[1:]
                    if kids and isinstance(kids[0], Text) and kids[0].src.startswith(" ") and m.name in DECL:  # the space ends the command
                        t = kids[0]
                        self.text(t.src[1:], t.start + 1, st, w, out)
                        kids = kids[1:]
                out += self.run(kids, st, w)
            elif isinstance(n, Macro):
                i = self.macro(n, nodes, i, style, wraps, out)
            else:
                self.atom(out, "raw", n.src, n, style, wraps)
        return out

    def color(self, m: Macro) -> str:
        return _rgb(m.opt[0].inner if m.opt else "", m.arg(), self.colors)

    def text(self, s: str, at: int, style, wraps, out: list[Ch]) -> None:
        for m in re.finditer(r"\s+|---?|``|''|[`'~]|.", s, re.S):
            t = m[0]
            c = " " if t.isspace() else {"---": "—", "--": "–", "``": "“", "''": "”", "`": "‘", "'": "’", "~": "\u00a0"}.get(t, t)
            out.append(Ch(c, at + m.start(), at + m.end(), style, None, wraps))

    def atom(self, out: list[Ch], kind: str, text: str, n: Node, style, wraps, keys: tuple = (), start: int = -1) -> None:
        s = n.start if start < 0 else start
        out.append(Ch(OBJ, s, n.end, style, Atom(kind, text, s, n.end, keys), wraps))

    def macro(self, n: Macro, nodes: list[Node], i: int, style, wraps, out: list[Ch]) -> int:
        name = n.name
        if name in _ACC and name != "~":
            nxt = nodes[i] if i < len(nodes) else None
            base, end = "", n.end
            if n.mand:
                base = to_plain(n.mand[0].children)
            elif isinstance(nxt, Group):
                base, end, i = to_plain(nxt.children), nxt.end, i + 1
            elif isinstance(nxt, Macro) and nxt.name in ("i", "j"):
                base, end, i = nxt.name, nxt.end, i + 1
            elif isinstance(nxt, Text) and nxt.src.strip():
                k = len(nxt.src) - len(nxt.src.lstrip())
                base, end = nxt.src[k], nxt.start + k + 1
                out.append(Ch(unicodedata.normalize("NFC", {"ı": "i"}.get(base, base) + _ACC[name]), n.start, end, style, None, wraps))
                self.text(nxt.src[k + 1 :], end, style, wraps, out)
                return i + 1
            if len(base) == 1:
                out.append(Ch(unicodedata.normalize("NFC", base + _ACC[name]), n.start, end, style, None, wraps))
            else:
                out.append(Ch(OBJ, n.start, end, style, Atom("raw", self.doc.text[n.start : end], n.start, end), wraps))
            return i
        if name in STYLES and n.mand:
            g = n.mand[-1]
            st = style | {STYLES[name]} if STYLES[name] else style
            if name == "hl" and (h := next((x[2:] for x in style if x.startswith("H:")), "")):
                st = style | {"h:" + h}
            out += self.run(g.children, st, (*wraps, (n.start, g.inner_start, g.inner_end, n.end)))
            return i
        if name == "IEEEPARstart" and len(n.mand) == 2:
            for g in n.mand:
                out += self.run(g.children, style, (*wraps, (n.start, g.inner_start, g.inner_end, n.end)))
            return i
        if name in ("textcolor", "colorbox") and len(n.mand) == 2:
            g = n.mand[1]
            out += self.run(g.children, style | {("c:" if name == "textcolor" else "h:") + self.color(n)}, (*wraps, (n.start, g.inner_start, g.inner_end, n.end)))
            return i
        if name == "href" and len(n.mand) == 2:
            g = n.mand[1]
            out += self.run(g.children, style | {"link"}, (*wraps, (n.start, g.inner_start, g.inner_end, n.end)))
            return i
        if name in ("\\", "newline"):
            nxt = nodes[i] if i < len(nodes) else None
            end = n.end
            if isinstance(nxt, Text) and (m := re.match(r"[ \t]*\n?[ \t]*", nxt.src)) and m[0]:
                end += len(m[0])
                out.append(Ch(BR, n.start, end, style, None, wraps))
                self.text(nxt.src[len(m[0]) :], end, style, wraps, out)
                return i + 1
            out.append(Ch(BR, n.start, end, style, None, wraps))
            return i
        if name in CHARS and len(CHARS[name]) == 1:
            end = n.end
            nxt = nodes[i] if i < len(nodes) else None
            if name.isalpha() and isinstance(nxt, Group) and not nxt.inner:
                end, i = nxt.end, i + 1
            elif name.isalpha() and isinstance(nxt, Text) and (m := re.match(r"[ \t]+|[ \t]*\n[ \t]*", nxt.src)):
                out.append(Ch(CHARS[name], n.start, end + len(m[0]), style, None, wraps))
                self.text(nxt.src[len(m[0]) :], nxt.start + len(m[0]), style, wraps, out)
                return i + 1
            out.append(Ch(CHARS[name], n.start, end, style, None, wraps))
            return i
        if name in ("LaTeX", "TeX"):
            self.atom(out, "word", name, n, style, wraps)
        elif name in specs.CITE and n.mand:
            keys = tuple(k.strip() for k in n.arg().split(",") if k.strip())
            shown = ", ".join(self.cites.get(k, k) for k in keys)
            if name.startswith(("citet", "Citet", "textcite")) and all("@" + k in self.cites for k in keys):
                shown = ", ".join(f"{self.cites['@' + k]} [{self.cites[k]}]" for k in keys)
            opt = [a.inner for a in n.opt if a.inner]
            self.atom(out, "cite", ("[%s]" if name != "citet" else "%s") % (shown + (", " + to_plain(opt[-1]) if opt else "")), n, style, wraps, keys)
        elif name in specs.REF and n.mand:
            k = n.arg()
            v = self.labels.get(k, k)
            self.atom(out, "ref", f"({v})" if name == "eqref" else v, n, style, wraps, tuple(k.split(",")))
        elif name == "label":
            self.atom(out, "label", n.arg(), n, style, wraps, (n.arg(),))
        elif name in ("footnote", "thanks", "footnotetext"):
            self.atom(out, "note", to_plain(n.mand[0].children) if n.mand else "", n, style, wraps)
        elif name in ("url", "nolinkurl"):
            self.atom(out, "link", n.arg(), n, style, wraps)
        elif name == "includegraphics":
            self.atom(out, "image", n.arg(), n, style, wraps)
        else:
            self.atom(out, "raw", n.src, n, style, wraps)
        return i


def _rgb(model: str, v: str, known: dict[str, str]) -> str:
    v = v.strip()
    try:
        if model == "HTML":
            return v.upper()[:6].rjust(6, "0")
        p = [float(x) for x in v.split(",")] if model else []
        if model == "RGB":
            return "".join(f"{int(x):02X}" for x in p)
        if model == "rgb":
            return "".join(f"{round(x * 255):02X}" for x in p)
        if model == "gray":
            return f"{round(p[0] * 255):02X}" * 3
    except (ValueError, IndexError):
        pass
    return known.get(v.split("!")[0], "777777")


def aux_numbers(aux: str) -> tuple[dict[str, str], dict[str, str]]:
    """Label numbers and citation numbers of the last build."""
    labels = {m[1]: to_plain(m[2]) for m in re.finditer(r"\\newlabel\{([^{}]*)\}\{\{((?:[^{}]|\{[^{}]*\})*)\}", aux) if m[2]}
    cites = {}
    for m in re.finditer(r"\\bibcite\{([^{}]*)\}\{(.*)\}\s*$", aux, re.M):
        if n := re.match(r"\{([^{}]*)\}\{[^{}]*\}", m[2]):
            cites[m[1]] = n[1]
            if who := re.match(r"\{[^{}]*\}\{[^{}]*\}\{\{((?:[^{}]|\{[^{}]*\})*)\}", m[2]):
                cites["@" + m[1]] = to_plain(who[1])  # author names, for \citet
        elif m[2].strip("{}").isdigit():
            cites[m[1]] = m[2].strip("{}")
    return labels, cites


def project(doc: Document, labels: dict[str, str] | None = None, cites: dict[str, str] | None = None, blank: int = -1) -> list[Seg]:
    """The blocks of a document. ``blank``: show an empty paragraph at this place, where the user pressed Enter."""
    t = doc.text
    il = _Inline(doc, labels or {}, cites or {})
    segs: list[Seg] = []

    def trimmed(ch: list[Ch]) -> list[Ch]:
        a, b = 0, len(ch)
        while a < b and ch[a].c == " ":
            a += 1
        while b > a and ch[b - 1].c == " " and t[ch[b - 1].s] == "\n":
            b -= 1
        ch = ch[a:b]
        if ch and ch[-1].c == " " and "\n" in t[ch[-1].s : ch[-1].e]:  # a typed space at the end of the line
            ch[-1].e = ch[-1].s + 1
        # Runs of spaces around invisible things look like one space
        return ch

    def block(kind: str, n0: int, n1: int, nodes: list[Node], box: tuple, **kw) -> Seg:
        ch = trimmed(il.run(nodes))
        s = Seg(kind, n0, n1, kw.pop("at", n0), ch, box=box, **kw)
        segs.append(s)
        return s

    def chip(n0: int, n1: int, title: str, **info) -> None:
        segs.append(Seg("chip", n0, n1, n1, info={"title": title, **info}))

    def raw(n0: int, n1: int, box: tuple) -> None:
        segs.append(Seg("raw", n0, n1, n0, [Ch(BR if c == "\n" else c, n0 + i, n0 + i + 1) for i, c in enumerate(t[n0:n1])], box=box))

    def paragraph(nodes: list[Node], box: tuple, role: str, item: dict | None) -> bool:
        """Emit a paragraph. Returns True when the list marker was used."""
        real = [n for n in nodes if not (isinstance(n, Text) and not n.src.strip())]
        if not real:
            return False
        if all(isinstance(n, Macro) and n.name == "label" for n in real) and segs and segs[-1].kind in ("heading", "title"):
            segs[-1].chars += [c for n in real for c in il.run([n])]
            segs[-1].end = real[-1].end
            return False
        if segs and segs[-1].kind == "heading" and not item:  # a label at the start belongs to the heading above
            while isinstance(real[0], Macro) and real[0].name == "label":
                segs[-1].chars += il.run([real[0]])
                segs[-1].end = real[0].end
                nodes = nodes[nodes.index(real[0]) + 1 :]
                real.pop(0)
        lead = []
        while real and isinstance(real[0], Macro) and (real[0].name in SILENT or real[0].name in DECL):
            lead.append(real.pop(0))
        if not real:
            if not item:
                return False
            real = nodes[-1:]
        a, b = real[0].start, real[-1].end
        first = nodes.index(real[0])
        body = nodes[first:]
        if all(isinstance(n, Comment) for n in real):
            chip(a, b, "% " + to_comment(real), kind="comment")
            return False
        if all(isinstance(n, Macro) and n.name not in STYLES and n.name not in CHARS and n.name not in specs.CITE and n.name not in specs.REF and n.name not in ("textcolor", "href", "url", "includegraphics", "footnote", "LaTeX", "TeX", "label")
               or isinstance(n, Comment) for n in real) and not item:
            m0 = next(n for n in real if isinstance(n, Macro))
            if m0.name in ("bibliography", "printbibliography", "bibliographystyle"):
                chip(a, b, "References", kind="bib")
            elif m0.name in ("input", "include", "subfile"):
                chip(a, b, f"File {m0.arg()}", kind="input", file=m0.arg())
            else:
                raw(a, b, box)
            return False
        # The whitespace after the text belongs to the gap, except for spaces on the same line
        kw = {"mark": item["mark"], "level": item["level"]} if item else {}
        block("item" if item else "para", item["start"] if item else a, b, body, box, role=role, at=a, **kw)
        return bool(item)

    def to_comment(ns: list[Node]) -> str:
        return " ".join(n.src.strip("% \n") for n in ns)[:160]

    def walk(nodes: list[Node], box: tuple, role: str = "", item: dict | None = None) -> None:
        cur: list[Node] = []
        used = False

        def flush() -> None:
            nonlocal cur, used, item
            if cur:
                if paragraph(cur, box, role, item if not used else None):
                    used = True
                cur = []

        for n in nodes:
            if isinstance(n, Par):
                flush()
            elif isinstance(n, Math) and n.display:
                flush()
                segs.append(Seg("math", n.start, n.end, n.end, box=box))
            elif isinstance(n, Macro) and n.name in specs.SECTIONS and n.mand:
                flush()
                g = n.mand[0]
                lv = specs.SECTIONS[n.name]
                block("heading", n.start, n.end, g.children, (n.start,), at=g.inner_start, level=lv, info={"star": n.star, "name": n.name})
            elif isinstance(n, Macro) and n.name in ("title", "Title") and n.mand:
                flush()
                g = n.mand[0]
                block("title", n.start, n.end, g.children, (n.start,), at=g.inner_start)
            elif isinstance(n, Macro) and n.name in ("abstract", "keywords") and n.mand:
                flush()
                g = n.mand[0]
                block("para", n.start, n.end, g.children, (n.start,), at=g.inner_start, role=n.name)
            elif isinstance(n, Macro) and n.name in ("author", "Author", "address", "affiliation", "affil", "ead", "cortext", "date", "institute", "markboth", "email", "thanks", "journal"):
                flush()
                last = segs[-1] if segs else None
                if last and last.kind == "chip" and last.info.get("kind") == "authors" and not t[last.end : n.start].strip():
                    last.end = n.end
                    last.info["title"] += "" if n.name not in ("author", "Author") else ", " + author_name(n)
                else:
                    chip(n.start, n.end, "Authors: " + author_name(n).replace("~", " ").rstrip(" ,") if n.name in ("author", "Author") else f"\\{n.name}", kind="authors")
            elif isinstance(n, Env):
                k = n.name
                if k in specs.MATH_ENVS:
                    flush()
                    segs.append(Seg("math", n.start, n.end, n.end, box=box, info={"number": number(n)}))
                elif k in LISTS:
                    flush()
                    listing(n, box, role, (item or {}).get("level", 0) + 1)
                elif k in FLOATS or k in ("tabular", "tabularx", "tabular*", "longtable"):
                    flush()
                    floating(n)
                elif k in CLEAR or k in doc.theorems:
                    flush()
                    r = CLEAR.get(k, "theorem:" + k)
                    walk(inner(n), (*box, n.start), r or role)
                else:
                    flush()
                    raw(n.start, n.end, box)
            elif isinstance(n, Group) and any(isinstance(x, (Par, Env)) for x in n.children):
                flush()
                raw(n.start, n.end, box)
            else:
                cur.append(n)
        flush()
        if item and not used:  # an empty list item
            segs.append(Seg("item", item["start"], item["at"], item["at"], box=box, mark=item["mark"], level=item["level"], role=role))

    def inner(n: Env) -> list[Node]:
        skip = {id(a) for a in n.args}
        return [c for c in n.children if id(c) not in skip]

    def number(n: Env) -> str:
        return ", ".join(il.labels[m.arg()] for m in n.walk() if isinstance(m, Macro) and m.name == "label" and m.arg() in il.labels)

    def listing(n: Env, box: tuple, role: str, level: int) -> None:
        groups: list[tuple[Macro | None, list[Node]]] = [(None, [])]
        for c in inner(n):
            if isinstance(c, Macro) and c.name == "item":
                groups.append((c, []))
            else:
                groups[-1][1].append(c)
        if any(not isinstance(x, (Text, Par)) or isinstance(x, Text) and x.src.strip() for x in groups[0][1]):
            ns = groups[0][1]
            raw(ns[0].start, ns[-1].end, (*box, n.start))
        k = 0
        for m, ns in groups[1:]:
            k += 1
            kind = LISTS[n.name]
            mark = to_plain(m.opt[0].children) if m.opt else {"bullet": "•◦▪·"[min(level, 4) - 1], "number": f"{k}." if level == 1 else f"({chr(96 + (k - 1) % 26 + 1)})", "term": "•"}[kind]
            at = m.end + (1 if t[m.end : m.end + 1] in (" ", "\n") and not (t[m.end : m.end + 1] == "\n") else 0)
            walk(ns, (*box, n.start), role, {"mark": mark, "level": level, "start": m.start, "at": at})

    def floating(n: Env) -> None:
        k = "table" if "tab" in n.name else "figure"
        imgs = [m.arg() for m in n.walk() if isinstance(m, Macro) and m.name == "includegraphics"]
        if k == "table" and not any(isinstance(m, Env) and m.name.startswith(("tabular", "longtable")) for m in n.walk()):
            k = "figure" if imgs else "raw"
        if k == "figure" and not imgs:
            return raw(n.start, n.end, ())
        cap = next((m for m in n.walk() if isinstance(m, Macro) and m.name == "caption" and m.mand and not any(isinstance(a, Env) and a is not n and a.name in ("subfigure", "subtable", "minipage") for a in m.ancestors())), None)
        lab = next((m.arg() for m in n.walk() if isinstance(m, Macro) and m.name == "label"), "")
        pic = Seg(k, n.start, n.end, n.end, info={"images": imgs, "number": il.labels.get(lab, ""), "label": lab, "cap": cap is not None})
        above = cap is not None and k == "table" and cap.start < next((e.start for e in n.walk() if isinstance(e, Env) and e is not n and e.name.startswith(("tabular", "longtable"))), 0)
        if not above:
            segs.append(pic)
        if cap is not None:
            g = cap.mand[0]
            block("caption", cap.start, cap.end, g.children, (cap.start,), at=g.inner_start, role=k, info={"number": il.labels.get(lab, "")}, mark=f"{k.title()} {il.labels.get(lab, '')}".strip())
        if above:
            segs.append(pic)
        return None

    def author_name(n: Macro) -> str:
        s = to_plain(n.mand[-1].children, {"IEEEmembership", "thanks", "IEEEauthorrefmark", "orcidlink", "IEEEauthorblockA", "ead", "email", "inst", "corref", "fnref"}) if n.mand else ""
        return " ".join(s.split())[:160]

    d = doc.document
    if d is None:
        walk(doc.children, ())
    else:
        pre = [m for m in doc.macros("title") if m.end <= d.body_start and m.mand]
        at = 0
        cls = doc.macro("documentclass")
        for m in pre:
            chip(at, m.start, f"Preamble · {cls.arg() if cls else ''}", kind="preamble")
            walk([m], ())
            at = m.end
        if t[at : d.body_start].strip() not in ("", "\\begin{document}"):
            chip(at, d.body_start, "Preamble, continued" if pre else f"Preamble · {cls.arg() if cls else ''}", kind="preamble")
        walk(inner(d), (d.start,))
        if t[d.end :].strip():
            chip(d.end, len(t), "Text after \\end{document}", kind="after")
    if blank >= 0:
        _blank(segs, t, blank)
    elif d is not None and not any(s.editable and s.start >= d.body_start for s in segs):
        segs.append(Seg("para", d.body_end, d.body_end, d.body_end, box=(d.start,), before="" if t[: d.body_end].endswith("\n") else "\n", after="\n"))
    return segs


def _blank(segs: list[Seg], t: str, p: int) -> None:
    """Show an empty paragraph at p, which lies between two blocks."""
    k = next((i for i, s in enumerate(segs) if s.start >= p), len(segs))
    near = segs[k - 1] if k and segs[k - 1].end <= p else segs[k] if k < len(segs) else None
    s = t[:p]
    e = t[p:]
    nb = len(s) - len(s.rstrip(" \t\n"))
    before = "\n" * max(0, 2 - s[len(s) - nb :].count("\n")) if s.strip() else ""
    after = "\n" * max(0, 2 - e[: len(e) - len(e.lstrip(" \t\n"))].count("\n")) if e.strip() else "\n"
    box = near.box if near and near.kind in ("para", "math", "raw") else ()
    segs.insert(k, Seg("para", p, p, p, box=box, before=before, after=after, role=near.role if near and near.kind == "para" and near.role not in ("abstract", "keywords") else "", info={"blank": True}))


# -- places ------------------------------------------------------------------------------
def source_pos(seg: Seg, i: int) -> int:
    """The source position of a caret before character i. It belongs to the text on its left."""
    if not seg.chars:
        return seg.at
    if i > 0:
        return seg.chars[min(i, len(seg.chars)) - 1].e
    return seg.chars[0].s


def find_pos(segs: list[Seg], p: int, prefer: str = "") -> tuple[int, int]:
    """Block and character index that show a source position."""
    best = None
    for k, s in enumerate(segs):
        if s.start <= p <= s.end and (s.editable or best is None):
            inside = s.editable and (not s.chars and s.at == p or s.chars and s.chars[0].s <= p <= s.chars[-1].e)
            if best is None or inside or not segs[best].editable:
                best = k
            if inside:
                break
    if best is None:
        best = next((k for k, s in enumerate(segs) if s.start >= p), len(segs) - 1)
        if best > 0 and segs[best].start > p and p - segs[best - 1].end < segs[best].start - p:
            best -= 1
    if best < 0:
        return 0, 0
    s = segs[best]
    return best, sum(1 for c in s.chars if c.e <= p) if s.chars else 0


def selection(segs: list[Seg], a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    """Source span of a selection from block/character a to b."""
    if a == b:
        p = source_pos(segs[a[0]], a[1])
        return p, p
    (ka, ia), (kb, ib) = a, b
    sa = segs[ka]
    lo = sa.chars[ia].s if ia < len(sa.chars) else source_pos(sa, ia) if sa.editable else sa.start
    sb = segs[kb]
    hi = sb.chars[ib - 1].e if ib > 0 and sb.chars else (sb.chars[0].s if sb.chars else sb.at) if sb.editable else sb.end
    return lo, max(lo, hi)


# -- editing -----------------------------------------------------------------------------
@dataclass
class Move:
    edits: list[Edit] = field(default_factory=list)
    caret: int = -1  # source position afterwards
    blank: int = -1  # show an empty paragraph here afterwards
    refused: str = ""


def escape(s: str, raw: bool = False) -> str:
    if raw:
        return s.replace(BR, "\n").replace("\u2029", "\n")
    out, open_q = [], False
    for i, c in enumerate(s):
        if c == '"':
            open_q = i == 0 or s[i - 1].isspace() or s[i - 1] in "(["
            out.append("``" if open_q else "''")
        else:
            out.append(SPECIAL.get(c, c))
    return "".join(out)


def insert_text(t: str, seg: Seg, i: int, s: str, pin: int = -1, latex: bool = False) -> Move:
    """``pin``: an exact source position, used right after a format was switched on. ``latex``: take ``s`` as it is."""
    if not seg.editable:
        return Move(refused="Double-click this block to edit it.")
    p = pin if pin >= 0 else source_pos(seg, i)
    raw = seg.kind == "raw"
    if latex:
        x = s
    elif s == '"' and not raw:
        prev = seg.chars[i - 1].c if i else " "
        x = "``" if prev.isspace() or prev in "([" else "''"
    elif s == " " and not raw and pin < 0 and (i and seg.chars[i - 1].c in (" ", BR) or i < len(seg.chars) and seg.chars[i].c == " "):
        return Move(caret=seg.chars[i].e if i < len(seg.chars) and seg.chars[i].c == " " else p)
    elif s == " " and not raw and pin < 0 and (i == 0 or p == seg.at and not seg.chars):
        return Move(caret=p)
    else:
        x = escape(s, raw)
        if not raw and "\n\n" in x and seg.kind in ("heading", "title", "caption"):
            x = re.sub(r"\s*\n\n\s*", " ", x)
    if not raw and x[:1].isalpha() and re.search(r"\\[A-Za-z]+$", t[max(0, p - 40) : p]):
        x = "{}" + x
    if not raw and x[-1:] == "\\" and t[p : p + 1].isalpha():
        x += " "
    x = seg.before + x + seg.after if seg.before or seg.after else x
    return Move([Edit(p, p, x)], p + len(x) - len(seg.after))


def delete(t: str, segs: list[Seg], a: tuple[int, int], b: tuple[int, int]) -> Move:
    """Delete everything between two places."""
    (ka, ia), (kb, ib) = a, b
    if a == b:
        return Move()
    if ka == kb:
        s = segs[ka]
        if not s.editable:
            return Move([Edit(*_grow(t, s.start, s.end), "")], s.start)
        return _delete_in(t, s, ia, ib)
    sa, sb = segs[ka], segs[kb]
    lo, hi = selection(segs, a, b)
    if not sa.editable or ia == 0 and sa.kind != "caption":
        lo = sa.start
    if not sb.editable or ib == len(sb.chars) and sb.kind != "caption" and lo == sa.start:
        hi = sb.end
    if _balanced(t[lo:hi]):
        if lo == sa.start and hi == sb.end:
            lo, hi = _grow(t, lo, hi)
        return Move([Edit(lo, hi, "")], lo)
    if sa.editable and sb.editable and ia == 0 and _balanced(t[sa.start : hi]):
        return Move([Edit(sa.start, hi, "")], sa.start)
    return Move(refused="The selection cuts through a command or an environment. Select whole blocks, or delete it in the source.")


def _grow(t: str, a: int, b: int) -> tuple[int, int]:
    """Take the empty lines around a removed block along, but keep one paragraph break."""
    while b < len(t) and t[b] in " \t":
        b += 1
    if t[b : b + 1] == "\n":
        b += 1
    if t[:a].endswith("\n\n"):
        while re.match(r"[ \t]*\n", t[b:]):
            b += re.match(r"[ \t]*\n", t[b:]).end()
    return a, b


def _delete_in(t: str, s: Seg, i: int, j: int) -> Move:
    gone = s.chars[i:j]
    spans = [(c.s, c.e) for c in gone]
    keep = s.chars[:i] + s.chars[j:]
    # A format whose whole text goes away goes away itself
    for w in {w for c in gone for w in c.wraps}:
        if not any(w[0] == x[0] and w[3] == x[3] for c in keep for x in c.wraps):
            spans.append((w[0], w[3]))
    spans.sort()
    out: list[list[int]] = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    lo = out[0][0]
    es = [Edit(a, b, "") for a, b in out]
    # Do not leave two spaces, which would look like one, and do not join a command with the next letter
    nxt = s.chars[j] if j < len(s.chars) else None
    if s.kind != "raw":
        if i and s.chars[i - 1].c == " " and nxt and nxt.c == " " and not nxt.atom:
            es.append(Edit(nxt.s, nxt.e, ""))
        elif nxt and nxt.c.isalpha() and re.search(r"\\[A-Za-z]+$", t[max(0, lo - 40) : lo]):
            es[0] = Edit(es[0].start, es[0].end, "{}")
    return Move(es, lo)


def split(t: str, segs: list[Seg], k: int, i: int) -> Move:
    """The Enter key."""
    s = segs[k]
    if s.kind == "raw":
        return insert_text(t, s, i, "\n")
    if not s.editable:
        return Move(blank=s.end, caret=s.end)
    p = source_pos(s, i)
    if s.info.get("blank"):
        return Move(blank=p, caret=p)
    if s.kind == "item":
        if not s.chars:  # Enter in an empty item ends the list
            return leave_list(t, segs, k)
        ls = t.rfind("\n", 0, s.start) + 1
        ind = re.match(r"[ \t]*", t[ls:])[0]
        cut = _reopen(s, i)
        x = f"{cut[0]}\n{ind}\\item {cut[1]}"
        if i < len(s.chars) and s.chars[i].c == " " and not s.chars[i].atom:
            return Move([Edit(p, s.chars[i].e, x)], p + len(x))
        return Move([Edit(p, p, x)], p + len(x))
    if s.kind in ("heading", "title", "caption"):
        if i == 0 and s.chars and s.kind == "heading":
            return Move(blank=s.start, caret=s.start)
        if i < len(s.chars) and s.kind == "heading" and not all(c.atom and c.atom.kind == "label" for c in s.chars[i:]):
            tail = t[p : s.chars[-1].e]
            if _balanced(tail) and s.chars[-1].e <= s.end:
                g_end = next((q for q in range(s.chars[-1].e, s.end) if t[q] == "}"), -1)
                if g_end >= 0 and "\\label" not in tail:
                    return Move([Edit(p, g_end, ""), Edit(s.end, s.end, "\n\n" + tail.strip())], s.end - (g_end - p) + 2)
        end = s.end
        if s.kind == "caption":
            f = next((x for x in segs if x.kind in ("figure", "table") and x.start <= s.start < x.end), None)
            end = f.end if f else s.end
        return Move(blank=end, caret=end)
    if i == 0:
        return Move(blank=s.start, caret=s.start)
    if i >= len(s.chars):
        return Move(blank=s.end, caret=s.end)
    c0, c1 = _reopen(s, i)
    e = s.chars[i].e if s.chars[i].c == " " and not s.chars[i].atom else p
    x = f"{c0}\n\n{c1}"
    return Move([Edit(p, e, x)], p + len(x))


def _reopen(s: Seg, i: int) -> tuple[str, str]:
    """Close the formats around the caret and open them again after a break."""
    if not 0 < i < len(s.chars):
        return "", ""
    both = [w for w in s.chars[i - 1].wraps if w in s.chars[i].wraps]
    return "}" * len(both), "".join(_DOC[0][w[0] : w[1]] for w in both)


_DOC = [""]  # the text that split works on; set by the caller through split_in


def split_in(t: str, segs: list[Seg], k: int, i: int) -> Move:
    _DOC[0] = t
    return split(t, segs, k, i)


def leave_list(t: str, segs: list[Seg], k: int) -> Move:
    """Take an item out of its list and make it a paragraph."""
    s = segs[k]
    b = t.rfind("\\begin", 0, s.start)
    first = not re.search(r"\\item(?![A-Za-z])", t[b : s.start])
    m = re.compile(r"\\(item(?![A-Za-z])|begin\s*\{|end\s*\{[^}]*\})").search(t, s.at if s.chars else s.start + 5)
    last = bool(m) and m[1].startswith("end")
    body = t[s.at : s.end].strip() if s.chars else ""
    a = s.start
    while a > 0 and t[a - 1] in " \t":
        a -= 1
    if first and last:
        p = t.find("}", b) + 1
        while t[p : p + 1] == "[":
            p = t.find("]", p) + 1
        x = body
        lead = "" if re.search(r"\n[ \t]*\n[ \t]*$", t[:b]) or not t[:b].strip() else "\n"
        return Move([Edit(b, m.end(), lead + x)], b + len(lead) + len(x), -1 if x else b + len(lead))
    if last:
        x = f"{t[m.start() : m.end()]}\n\n{body}" if body else t[m.start() : m.end()]
        return Move([Edit(a, m.end(), x)], a + len(x), -1 if body else a + len(x))
    if first:
        begin = t[b : s.start].rstrip()
        rest = s.end if s.chars else s.at
        x = f"{body}\n\n{begin}"
        return Move([Edit(b, rest, x)], b + len(body), -1 if body else b)
    return Move(refused="Only the first or last item can leave the list. Use the list button to split the list.")


def join(t: str, segs: list[Seg], k: int) -> Move:
    """Backspace at the start of block k."""
    s = segs[k]
    if s.info.get("blank"):
        prev = segs[k - 1] if k else None
        return Move(caret=source_pos(prev, len(prev.chars)) if prev and prev.editable else prev.end if prev else 0, blank=-1)
    if s.kind == "heading":
        g0 = s.chars[0].s if s.chars else s.at
        g1 = t.find("}", max([c.e for c in s.chars if c.e <= s.end], default=s.at))
        inner_ = t[g0:g1] if g1 > 0 else ""
        lab = t[g1 + 1 : s.end]
        if not _balanced(inner_):
            return Move(refused="Change this heading in the source.")
        return Move([Edit(s.start, s.end, inner_ + lab)], s.start, s.start if not inner_ + lab else -1)
    if k == 0:
        return Move()
    p = segs[k - 1]
    if s.kind == "item":
        if p.kind == "item" and p.box == s.box and p.level == s.level:
            a, b = source_pos(p, len(p.chars)), s.chars[0].s if s.chars else s.at
            sep = " " if s.chars and p.chars else ""
            return Move([Edit(a, b, sep)], a + len(sep)) if _balanced(t[a:b]) else Move(refused="These items cannot be joined.")
        return leave_list(t, segs, k)
    if not s.editable:
        return Move(refused="Select the block to delete it.")
    if p.kind == "chip":
        return Move(refused="This is the start of the text.")
    if not p.editable or p.kind == "raw" or s.kind == "raw":
        return Move(refused="Select the block above and press Delete to remove it.")
    if not s.chars:
        return Move()
    if s.kind == "para" and p.box == s.box or p.kind in ("heading", "item") and s.kind == "para":
        a, b = p.end if p.kind != "heading" else 0, s.chars[0].s
        if p.kind == "heading":
            return Move(refused="Text cannot be joined to a heading. Press Delete at the end of the heading in the source to do this.")
        a = source_pos(p, len(p.chars))
        if _balanced(t[a:b]) and not re.search(r"\\(begin|end|item)\b", t[a:b]):
            sep = "" if p.chars and p.chars[-1].c == " " else " "
            return Move([Edit(a, b, sep)], a + len(sep))
    return Move(refused="These blocks cannot be joined here.")
