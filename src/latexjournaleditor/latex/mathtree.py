"""Math as an editable tree.

``parse_math`` reads LaTeX math, ``tex()`` writes it. Whatever the tree does not
model (``\\label``, ``\\tag``, own macros with arguments, comments) becomes a Raw
atom that carries its source, so nothing is lost when an equation is edited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import symbols as S

MATRICES = {"matrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": (r"\{", r"\}"), "vmatrix": ("|", "|"), "Vmatrix": (r"\|", r"\|"),
            "smallmatrix": ("", ""), "cases": (r"\{", "."), "dcases": (r"\{", "."), "rcases": (".", r"\}"), "array": ("", ""), "aligned": ("", ""), "gathered": ("", ""), "split": ("", "")}
ALIGNED = {"aligned", "split", "alignedat"}


class Item:
    def rows(self) -> list[Row]:
        """Editable parts, in the order the cursor visits them."""
        return []

    def tex(self) -> str:
        raise NotImplementedError


@dataclass
class Row:
    items: list[Item] = field(default_factory=list)

    def tex(self) -> str:
        out = ""
        for it in self.items:
            t = it.tex()
            if out and t[:1].isalpha() and re.search(r"\\[A-Za-z]+$", out):
                out += " "
            out += t
        return out


@dataclass
class Sym(Item):
    t: str

    def tex(self) -> str:
        return self.t


@dataclass
class Raw(Item):
    t: str

    def tex(self) -> str:
        return self.t


@dataclass
class Frac(Item):
    num: Row
    den: Row
    cmd: str = r"\frac"

    def rows(self):
        return [self.num, self.den]

    def tex(self) -> str:
        return f"{self.cmd}{{{self.num.tex()}}}{{{self.den.tex()}}}"


@dataclass
class Sqrt(Item):
    body: Row
    index: Row | None = None

    def rows(self):
        return [self.index, self.body] if self.index is not None else [self.body]

    def tex(self) -> str:
        return r"\sqrt" + (f"[{self.index.tex()}]" if self.index is not None else "") + f"{{{self.body.tex()}}}"


@dataclass
class Script(Item):
    """``base`` with a subscript and/or superscript. ``limits``: '', \\limits or \\nolimits."""

    base: Row
    sub: Row | None = None
    sup: Row | None = None
    limits: str = ""

    def rows(self):
        return [r for r in (self.base, self.sub, self.sup) if r is not None]

    def tex(self) -> str:
        b = self.base.tex()
        if len(self.base.items) > 1:
            b = "{" + b + "}"
        out = b + self.limits
        for mark, r in (("_", self.sub), ("^", self.sup)):
            if r is not None:
                if mark == "^" and r.items and all(isinstance(i, Sym) and i.t == r"\prime" for i in r.items) and self.sub is None:
                    out += "'" * len(r.items)
                    continue
                t = r.tex()
                out += mark + (t if len(t) == 1 and t not in "%&#~ " else "{" + t + "}")
        return out


@dataclass
class Fence(Item):
    left: str
    right: str
    body: Row
    auto: bool = False  # typed as a plain bracket: \\left and \\right only when the content is tall

    def rows(self):
        return [self.body]

    def tex(self) -> str:
        sp = " " if re.search(r"[A-Za-z]$", self.left) and self.left.startswith("\\") else ""
        b = self.body.tex()
        if self.auto and not re.search(r"\\(?:[dt]?frac|cfrac|sum|prod|int|begin|binom|bigcup|bigcap|left)", b):
            return self.left + b + self.right
        end = " " if re.search(r"\\[A-Za-z]+$", b) else ""
        return f"\\left{self.left}{sp if b[:1].isalpha() else ''}{b}{end}\\right{self.right}"


@dataclass
class Style(Item):
    """Accents and alphabets: ``\\hat{x}``, ``\\mathbf{A}``."""

    cmd: str
    body: Row

    def rows(self):
        return [self.body]

    def tex(self) -> str:
        return f"{self.cmd}{{{self.body.tex()}}}"


@dataclass
class Words(Item):
    cmd: str
    text: str

    def tex(self) -> str:
        return f"{self.cmd}{{{self.text}}}"


@dataclass
class Group(Item):
    body: Row

    def rows(self):
        return [self.body]

    def tex(self) -> str:
        return "{" + self.body.tex() + "}"


@dataclass
class Matrix(Item):
    env: str
    cells: list[list[Row]]
    spec: str = ""  # array columns, or the optional argument
    seps: list[str] = field(default_factory=list)  # what ended each line, for \\[2pt] and \hline

    def rows(self):
        return [c for r in self.cells for c in r]

    def tex(self) -> str:
        lines = []
        for i, r in enumerate(self.cells):
            sep = (self.seps[i] if i < len(self.seps) else "") or (r"\\" if i < len(self.cells) - 1 else "")
            lines.append(" & ".join(c.tex() for c in r) + (" " + sep if sep else ""))
        return f"\\begin{{{self.env}}}{self.spec}\n" + "\n".join(lines) + f"\n\\end{{{self.env}}}"


_TOK = re.compile(r"\\[A-Za-z]+\*?|\\.|%[^\n]*\n?|\s+|.", re.S)


class _P:
    def __init__(self, s: str):
        self.t = _TOK.findall(s)
        self.i = 0

    def peek(self) -> str:
        return self.t[self.i] if self.i < len(self.t) else ""

    def ws(self) -> None:
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1

    def raw_group(self, open_: str = "{", close: str = "}") -> str | None:
        """Source of a balanced group, without the braces; None if there is none."""
        k = self.i
        self.ws()
        if self.peek() != open_:
            self.i = k
            return None
        depth, a = 0, self.i + 1
        while self.i < len(self.t):
            c = self.t[self.i]
            if c == "{" or c == open_:
                depth += 1
            elif c == "}" and open_ == "{" or c == close and depth == 1:
                depth -= 1
            elif c == "}":
                depth -= 1
            self.i += 1
            if depth == 0:
                return "".join(self.t[a : self.i - 1])
        self.i = k
        return None

    def arg(self) -> Row:
        g = self.raw_group()
        if g is not None:
            return parse_math(g)
        self.ws()
        if self.peek() in ("", "}", "&", r"\\", r"\right", r"\end"):
            return Row()
        a = self.atom()
        return Row([a] if a else [])

    def row(self, stop: set[str]) -> Row:
        items: list[Item] = []
        while self.i < len(self.t):
            c = self.peek()
            if c in stop:
                break
            if c.isspace():
                self.i += 1
                continue
            if c in ("_", "^", "'"):
                self.script(items)
                continue
            if c in (r"\limits", r"\nolimits"):
                self.i += 1
                self.ws()
                if items:
                    items[-1] = Script(Row([items[-1]]), limits=c)
                continue
            if a := self.atom():
                items.append(a)
        return Row(items)

    def script(self, items: list[Item]) -> None:
        c = self.peek()
        base = items.pop() if items else None
        s = base if isinstance(base, Script) and (c != "_" or base.sub is None) and (c != "^" or base.sup is None) else Script(Row([base] if base else []))
        if c == "'":
            n = 0
            while self.peek() == "'":
                n += 1
                self.i += 1
            primes: list[Item] = [Sym(r"\prime") for _ in range(n)]
            if s.sup is None:
                s.sup = Row(primes)
                if self.peek() == "^":
                    self.i += 1
                    s.sup.items += self.arg().items
            else:
                s = Script(Row([s]), None, Row(primes))
        else:
            self.i += 1
            r = self.arg()
            if c == "_":
                s.sub = r
            else:
                s.sup = r
        items.append(s)

    def delim(self) -> str:
        self.ws()
        d = self.peek()
        self.i += 1
        return d

    def atom(self) -> Item | None:
        c = self.peek()
        self.i += 1
        if c == "{":
            self.i -= 1
            g = self.raw_group()
            if g is None:
                self.i += 1
                return Raw("{")
            return Group(parse_math(g))
        if c.startswith("%"):
            return Raw(c if c.endswith("\n") else c + "\n")
        if not c.startswith("\\") or len(c) == 1:
            return Sym(c)
        if c in (r"\frac", r"\dfrac", r"\tfrac", r"\cfrac", r"\binom", r"\dbinom", r"\tbinom"):
            a = self.arg()
            return Frac(a, self.arg(), c)
        if c == r"\sqrt":
            ix = self.raw_group("[", "]")
            return Sqrt(self.arg(), parse_math(ix) if ix is not None else None)
        if c in S.ACCENTS or c in S.ALPHABETS:
            return Style(c, self.arg())
        if c in S.TEXTS:
            g = self.raw_group()
            return Words(c, g) if g is not None else Raw(c)
        if c == r"\left":
            left = self.delim()
            k = self.i
            body = self.row({r"\right"})
            if self.peek() != r"\right":
                self.i = k
                return Raw(r"\left" + left)
            self.i += 1
            return Fence(left, self.delim(), body)
        if c == r"\begin":
            return self.env()
        if c in S.CHAR or c in S.SPACES or c in S.FUNCTIONS or c in (r"\displaystyle", r"\textstyle", r"\middle") or not c[1].isalpha():
            return Sym(c)
        # Unknown command: keep it with every argument that follows directly.
        out = c
        while self.peek() in ("{", "["):
            o = self.peek()
            g = self.raw_group(o, "}" if o == "{" else "]")
            if g is None:
                break
            out += o + g + ("}" if o == "{" else "]")
        return Raw(out)

    def env(self) -> Item:
        k = self.i
        name = self.raw_group()
        if name not in MATRICES:
            # Not modelled: raw up to the matching end
            depth, a = 1, k
            while self.i < len(self.t) and name is not None:
                c = self.t[self.i]
                self.i += 1
                if c in (r"\begin", r"\end"):
                    j = self.i
                    if self.raw_group() == name:
                        depth += 1 if c == r"\begin" else -1
                        if depth == 0:
                            return Raw(r"\begin" + "".join(self.t[a : self.i]))
                    else:
                        self.i = j
            self.i = k
            return Raw(r"\begin")
        spec = ""
        o = self.raw_group("[", "]")
        if o is not None:
            spec += f"[{o}]"
        if name == "array" and (g := self.raw_group()) is not None:
            spec += f"{{{g}}}"
        cells: list[list[Row]] = [[]]
        seps: list[str] = []
        while True:
            cells[-1].append(self.row({"&", r"\\", r"\end"}))
            c = self.peek()
            if c == "&":
                self.i += 1
            elif c == r"\\":
                self.i += 1
                sep = r"\\"
                if self.peek() == "*":
                    self.i += 1
                    sep += "*"
                g = self.raw_group("[", "]") if self.peek() == "[" else None
                if g is not None:
                    sep += f"[{g}]"
                k2 = self.i
                self.ws()
                while self.peek() == r"\hline":
                    self.i += 1
                    sep += r" \hline"
                    self.ws()
                self.i = max(self.i, k2)
                seps.append(sep)
                cells.append([])
            else:
                if c == r"\end":
                    self.i += 1
                    self.raw_group()
                break
        if len(cells) > 1 and len(cells[-1]) == 1 and not cells[-1][0].items:
            cells.pop()
        n = max(len(r) for r in cells)
        for r in cells:
            r += [Row() for _ in range(n - len(r))]
        return Matrix(name, cells, spec, seps)


def parse_math(s: str) -> Row:
    p = _P(s)
    out = p.row(set())
    return out


def needed_packages(tex: str) -> list[str]:
    cmds = set(re.findall(r"\\[A-Za-z]+", tex))
    out = {S.PACKAGE[c] for c in cmds if c in S.PACKAGE}
    if re.search(r"\\begin\{(aligned|gathered|split|[pbBvV]?matrix|cases|smallmatrix|align|gather|multline)", tex):
        out.add("amsmath")
    if re.search(r"\\begin\{[dr]cases", tex):
        out.add("mathtools")
    return sorted(out)


def normal(s: str) -> str:
    """Math source with insignificant spaces removed, to compare two versions."""
    out, prev = [], ""
    for t in _TOK.findall(s):
        if t.isspace() or t.startswith("%"):
            continue
        if prev.startswith("\\") and prev[-1].isalpha() and t[0].isalpha():
            out.append(" ")
        out.append(t)
        prev = t
    return "".join(out)


# -- wrappers -----------------------------------------------------------------
DISPLAY = ["equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*"]


@dataclass
class Equation:
    """A whole display or inline formula: the wrapper, its lines and its labels."""

    env: str  # "$", "\\[", or an environment name
    lines: list[list[Row]]
    labels: list[str] = field(default_factory=list)  # one per line, "" = none
    tags: list[str] = field(default_factory=list)  # \nonumber, \notag or \tag{..}

    def tex(self) -> str:
        if self.env == "$":
            return "$" + self.lines[0][0].tex() + "$"
        n = len(self.lines)
        lab = self.labels + [""] * (n - len(self.labels))
        tag = self.tags + [""] * (n - len(self.tags))
        rows = []
        for i, l in enumerate(self.lines):
            s = " &".join(c.tex() for c in l)
            if tag[i]:
                s += " " + tag[i]
            if lab[i]:
                s += f" \\label{{{lab[i]}}}" if n > 1 else f"\n  \\label{{{lab[i]}}}"
            rows.append("  " + s.strip())
        body = " \\\\\n".join(rows)
        return f"\\[\n{body}\n\\]" if self.env == "\\[" else f"\\begin{{{self.env}}}\n{body}\n\\end{{{self.env}}}"


_LABEL = re.compile(r"\s*\\label\s*\{([^{}]*)\}")
_TAG = re.compile(r"\s*(\\nonumber|\\notag|\\tag\*?\s*\{[^{}]*\})")


def parse_equation(src: str) -> Equation:
    s = src.strip()
    if m := re.fullmatch(r"\\begin\{([A-Za-z]+\*?)\}(.*)\\end\{\1\}", s, re.S):
        env, body = m[1], m[2]
    elif s.startswith("\\["):
        env, body = "\\[", s[2:-2]
    elif s.startswith("$$"):
        env, body = "\\[", s[2:-2]
    elif s.startswith("\\("):
        env, body = "$", s[2:-2]
    elif s.startswith("$"):
        env, body = "$", s[1:-1]
    else:
        env, body = "equation", s
    if env in ("displaymath", "math", "eqnarray", "eqnarray*") or env not in DISPLAY and env not in ("$", "\\["):
        env = {"displaymath": "\\[", "math": "$", "eqnarray": "align", "eqnarray*": "align*"}.get(env, env)
    if env in ("$", "\\["):
        return Equation(env, [[parse_math(body)]], [""], [""])
    p, lines, labels, tags = _P(body), [[]], [], []

    def finish(row: Row) -> Row:
        """Take labels and tags out of the line."""
        keep: list[Item] = []
        for it in row.items:
            if isinstance(it, Raw) and (m := _LABEL.fullmatch(it.t)):
                labels[-1] = m[1]
            elif isinstance(it, Raw) and _TAG.fullmatch(it.t):
                tags[-1] = it.t.strip()
            else:
                keep.append(it)
        return Row(keep)

    labels.append("")
    tags.append("")
    while True:
        lines[-1].append(finish(p.row({"&", r"\\"})))
        c = p.peek()
        p.i += 1
        if c == r"\\":
            if p.peek() == "[":
                p.raw_group("[", "]")
            lines.append([])
            labels.append("")
            tags.append("")
        elif c != "&":
            break
    if len(lines) > 1 and all(not r.items for r in lines[-1]) and not labels[-1]:
        lines.pop(), labels.pop(), tags.pop()
    return Equation(env, lines, labels, tags)
