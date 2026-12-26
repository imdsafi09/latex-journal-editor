"""A lossless LaTeX parser.

The result is a tree of spans into the original text. Joining the spans of the
top-level nodes always gives back the input exactly, whatever the input is.
Errors never stop the parser; they are recorded and it carries on.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import specs

DEFINING = {
    "newcommand", "renewcommand", "providecommand", "DeclareRobustCommand", "DeclareMathOperator", "def", "gdef", "edef", "xdef",
    "newenvironment", "renewenvironment", "NewDocumentCommand", "RenewDocumentCommand", "ProvideDocumentCommand",
    "DeclareDocumentCommand", "NewDocumentEnvironment", "RenewDocumentEnvironment",
}
MAX_DEPTH = 120  # nested deeper than this, braces are treated as plain text


class Node:
    __slots__ = ("start", "end", "children", "parent", "doc")
    kind = "node"

    def __init__(self, start: int, end: int, children: list[Node] | None = None):
        self.start, self.end = start, end
        self.children: list[Node] = children if children is not None else []
        self.parent: Node | None = None

    @property
    def src(self) -> str:
        return self.doc.text[self.start : self.end]

    def walk(self) -> Iterator[Node]:
        """This node and everything below it, in document order."""
        stack = [self]
        while stack:
            n = stack.pop()
            yield n
            stack.extend(reversed(n.children))

    def ancestors(self) -> Iterator[Node]:
        p = self.parent
        while p is not None:
            yield p
            p = p.parent

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.start}:{self.end} {self.src[:40]!r}>"


class Text(Node):
    __slots__ = ()
    kind = "text"


class Par(Node):
    """A blank line."""

    __slots__ = ()
    kind = "par"


class Comment(Node):
    __slots__ = ()
    kind = "comment"


class Group(Node):
    __slots__ = ("inner_start", "inner_end")
    kind = "group"

    @property
    def inner(self) -> str:
        return self.doc.text[self.inner_start : self.inner_end]


class Arg(Group):
    """An argument of a command or environment. ``spec`` is o, m, u, d or s."""

    __slots__ = ("spec",)
    kind = "arg"


class Macro(Node):
    __slots__ = ("name", "args")
    kind = "macro"

    @property
    def star(self) -> bool:
        return any(a.spec == "s" for a in self.args)

    @property
    def mand(self) -> list[Arg]:
        return [a for a in self.args if a.spec in "mud"]

    @property
    def opt(self) -> list[Arg]:
        return [a for a in self.args if a.spec == "o"]

    def arg(self, i: int = 0, default: str = "") -> str:
        m = self.mand
        return m[i].inner if i < len(m) else default


class Env(Node):
    __slots__ = ("name", "args", "body_start", "body_end", "closed")
    kind = "env"

    @property
    def body(self) -> str:
        return self.doc.text[self.body_start : self.body_end]

    @property
    def mand(self) -> list[Arg]:
        return [a for a in self.args if a.spec in "mud"]

    @property
    def opt(self) -> list[Arg]:
        return [a for a in self.args if a.spec == "o"]


class Math(Node):
    __slots__ = ("display", "inner_start", "inner_end")
    kind = "math"

    @property
    def inner(self) -> str:
        return self.doc.text[self.inner_start : self.inner_end]


class Verb(Node):
    __slots__ = ()
    kind = "verb"


@dataclass
class SyntaxIssue:
    message: str
    pos: int
    code: str
    severity: str = "error"


@dataclass
class MacroDef:
    name: str
    nargs: int
    body: str
    start: int
    end: int
    how: str  # newcommand, def, ...
    optional: bool = False


@dataclass
class Document:
    text: str
    children: list[Node] = field(default_factory=list)
    issues: list[SyntaxIssue] = field(default_factory=list)
    defs: dict[str, MacroDef] = field(default_factory=dict)
    env_defs: dict[str, tuple[int, int]] = field(default_factory=dict)
    theorems: dict[str, tuple[int, int]] = field(default_factory=dict)
    _lines: list[int] | None = field(default=None, repr=False)

    def walk(self) -> Iterator[Node]:
        for c in self.children:
            yield from c.walk()

    def live(self) -> Iterator[Node]:
        """Like walk, but skips the insides of macro definitions."""
        stack = list(reversed(self.children))
        while stack:
            n = stack.pop()
            yield n
            if not (n.kind == "macro" and n.name in DEFINING):
                stack.extend(reversed(n.children))

    def macros(self, *names: str) -> Iterator[Macro]:
        want = set(names)
        for n in self.live():
            if isinstance(n, Macro) and (not want or n.name in want):
                yield n

    def macro(self, *names: str) -> Macro | None:
        return next(self.macros(*names), None)

    def envs(self, *names: str) -> Iterator[Env]:
        want = set(names)
        for n in self.live():
            if isinstance(n, Env) and (not want or n.name in want):
                yield n

    def env(self, *names: str) -> Env | None:
        return next(self.envs(*names), None)

    @property
    def document(self) -> Env | None:
        return next((c for c in self.children if isinstance(c, Env) and c.name == "document"), None)

    def node_at(self, pos: int) -> Node | None:
        """The innermost node that contains ``pos``."""
        found, level = None, self.children
        while True:
            lo, hi, hit = 0, len(level), None
            while lo < hi:
                mid = (lo + hi) // 2
                if level[mid].end <= pos:
                    lo = mid + 1
                else:
                    hi = mid
            if lo < len(level) and level[lo].start <= pos:
                hit = level[lo]
            if hit is None:
                return found
            found, level = hit, hit.children

    def line_of(self, pos: int) -> int:
        """1-based line number."""
        import bisect

        if self._lines is None:
            self._lines = [0, *(m.end() for m in re.finditer("\n", self.text))]
        return bisect.bisect_right(self._lines, pos)


_RUN = re.compile(r"[^\\{}$%\n\]]+")
_NAME = re.compile(r"[a-zA-Z]+")
_NAME_AT = re.compile(r"[a-zA-Z@]+")
_NAME_X = re.compile(r"[a-zA-Z@_:]+")
_BLANK = re.compile(r"\n[ \t]*\n\s*")
_ENVNAME = re.compile(r"\s*\{([^{}\\\n]*)\}")
_ALIAS_B = re.compile(r"\s*\\begin\s*\{([a-zA-Z*]+)\}\s*$")
_ALIAS_E = re.compile(r"\s*\\end\s*\{([a-zA-Z*]+)\}\s*$")


class Parser:
    def __init__(self, text: str, *, package: bool = False, macros: dict[str, str] | None = None,
                 envs: dict[str, str] | None = None, aliases: dict[str, tuple[str, bool]] | None = None):
        self.t = text
        self.n = len(text)
        self.doc = Document(text)
        self.at = package  # @ is a letter
        self.expl = False
        self.macros = dict(specs.MACROS)
        self.macros.update(macros or {})
        self.envs = dict(specs.ENVS)
        self.envs.update(envs or {})
        # \be -> ("equation", True): opens an equation
        self.alias: dict[str, tuple[str, bool]] = dict(aliases or {})
        self.depth = 0
        self.open: list[tuple[str, str]] = []  # ("}", ""), ("env", name), ("math", closer)

    # -- helpers ----------------------------------------------------------
    def issue(self, msg: str, pos: int, code: str, severity: str = "error") -> None:
        if len(self.doc.issues) < 500:
            self.doc.issues.append(SyntaxIssue(msg, pos, code, severity))

    def mk(self, cls, start: int, end: int, children: list[Node] | None = None, **kw):
        n = cls(start, end, children)
        n.doc = self.doc
        for k, v in kw.items():
            setattr(n, k, v)
        for c in n.children:
            c.parent = n
        return n

    def skip_ws(self, i: int, comments: bool = True) -> int:
        """Skip blanks before an argument, but never a blank line."""
        t, n = self.t, self.n
        nl = 0
        while i < n:
            c = t[i]
            if c == "\n":
                nl += 1
                if nl > 1:
                    return -1
                i += 1
            elif c in " \t":
                i += 1
            elif c == "%" and comments:
                j = t.find("\n", i)
                if j < 0:
                    return n
                i = j + 1
                while i < n and t[i] in " \t":
                    i += 1
                nl = 0
            else:
                break
        return i

    def match_bracket(self, i: int) -> int:
        """Position of the ``]`` closing the ``[`` at ``i``, or -1."""
        t, depth, sq = self.t, 0, 0
        lim = min(self.n, i + 20000)
        j = i + 1
        while j < lim:
            c = t[j]
            if c == "\\":
                j += 2
                continue
            if c == "%":
                k = t.find("\n", j)
                if k < 0:
                    return -1
                j = k
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth < 0:
                    return -1
            elif c == "[" and depth == 0:
                sq += 1
            elif c == "]" and depth == 0:
                if sq == 0:
                    return j
                sq -= 1
            elif c == "\n" and depth == 0 and _BLANK.match(t, j):
                return -1
            j += 1
        return -1

    def raw_group(self, i: int) -> int:
        """End of the brace group at ``i``, counting braces only."""
        t, d, j = self.t, 0, i
        while j < self.n:
            c = t[j]
            if c == "\\":
                j += 2
                continue
            if c == "{":
                d += 1
            elif c == "}":
                d -= 1
                if d == 0:
                    return j + 1
            j += 1
        return -1

    # -- main loop --------------------------------------------------------
    def nodes(self, i: int, stop: int, closer: str, mode: str, raw: bool = False) -> tuple[list[Node], int, bool]:
        """Parse until ``closer`` ('}', 'env:NAME', '$', '$$', '\\)', '\\]' or '').

        Returns the nodes, the position of the closer, and whether it was found.
        """
        t = self.t
        out: list[Node] = []
        add = out.append
        while i < stop:
            c = t[i]
            if c == "\\":
                if closer in ("\\)", "\\]") and t.startswith(closer, i):
                    return out, i, True
                if t.startswith("\\end", i) and not raw and not t[i + 4 : i + 5].isalpha():
                    m = _ENVNAME.match(t, i + 4)
                    if m:
                        name = m[1]
                        if closer == "env:" + name:
                            return out, i, True
                        if ("env", name) in self.open:
                            return out, i, False
                        self.issue(f"\\end{{{name}}} has no matching \\begin{{{name}}}", i, "stray-end")
                        add(self.mk(Macro, i, m.end(), name="end", args=[]))
                        i = m.end()
                        continue
                node = self.control(i, stop, mode, raw)
                if node is None:  # alias that closes the current environment
                    return out, i, True
                add(node)
                i = node.end
            elif c == "{":
                if self.depth >= MAX_DEPTH:
                    add(self.mk(Text, i, i + 1))
                    i += 1
                    continue
                g = self.group(i, stop, mode, raw)
                add(g)
                i = g.end
            elif c == "}":
                if closer == "}":
                    return out, i, True
                if ("}", "") in self.open:
                    return out, i, False
                self.issue("Unexpected closing brace }", i, "stray-brace")
                add(self.mk(Text, i, i + 1))
                i += 1
            elif c == "$" and not raw:
                dd = t.startswith("$$", i)
                if closer in ("$", "$$"):
                    if closer == "$$" and not dd:
                        self.issue("Display math opened with $$ is closed with $", i, "math-closer")
                    return out, i, True
                if mode == "math":  # a $ inside \[ or an equation
                    self.issue("$ inside a math environment", i, "nested-math")
                    add(self.mk(Text, i, i + 1))
                    i += 1
                    continue
                w = 2 if dd else 1
                node = self.math(i, w, "$" * w, dd, stop)
                add(node)
                i = node.end
            elif c == "%":
                j = t.find("\n", i, stop)
                j = stop if j < 0 else j + 1
                add(self.mk(Comment, i, j))
                i = j
            elif c == "\n":
                m = _BLANK.match(t, i, stop)
                if m:
                    if closer in ("$", "\\)", "$$", "\\]"):
                        return out, i, False
                    add(self.mk(Par, i, m.end()))
                    i = m.end()
                else:
                    j = i + 1
                    m2 = _RUN.match(t, j, stop)
                    e = m2.end() if m2 else j
                    add(self.mk(Text, i, e))
                    i = e
            else:
                m = _RUN.match(t, i, stop)
                e = m.end() if m else i + 1
                add(self.mk(Text, i, e))
                i = e
        return out, i, closer == ""

    def group(self, i: int, stop: int, mode: str, raw: bool, cls=Group, **kw) -> Group:
        self.depth += 1
        self.open.append(("}", ""))
        ch, e, ok = self.nodes(i + 1, stop, "}", mode, raw)
        self.open.pop()
        self.depth -= 1
        if not ok:
            self.issue("Opening brace { is never closed", i, "open-brace")
        return self.mk(cls, i, e + 1 if ok else e, ch, inner_start=i + 1, inner_end=e, **kw)

    def math(self, i: int, w: int, closer: str, display: bool, stop: int) -> Math:
        self.depth += 1
        self.open.append(("math", closer))
        ch, e, ok = self.nodes(i + w, stop, closer, "math")
        self.open.pop()
        self.depth -= 1
        if not ok:
            self.issue(f"Math opened with {self.t[i:i + w]} is never closed", i, "open-math")
            return self.mk(Math, i, e, ch, display=display, inner_start=i + w, inner_end=e)
        cw = 2 if closer != "$" and self.t.startswith(closer, e) else 1
        return self.mk(Math, i, e + cw, ch, display=display, inner_start=i + w, inner_end=e)

    def control(self, i: int, stop: int, mode: str, raw: bool) -> Node | None:
        t = self.t
        pat = _NAME_X if self.expl else _NAME_AT if self.at else _NAME
        m = pat.match(t, i + 1, stop)
        if not m:
            # control symbol
            c = t[i + 1 : i + 2]
            if i + 1 >= stop:
                return self.mk(Text, i, i + 1)
            if c in "([" and not raw and mode == "text" and self.depth < MAX_DEPTH:
                return self.math(i, 2, "\\)" if c == "(" else "\\]", c == "[", stop)
            node = self.mk(Macro, i, i + 2, name=c, args=[])
            if c == "\\":
                j = i + 2
                if t[j : j + 1] == "*":
                    node.args.append(self.mk(Arg, j, j + 1, spec="s", inner_start=j, inner_end=j + 1))
                    j += 1
                if t[j : j + 1] == "[" and (e := self.match_bracket(j)) > 0 and e < stop and re.fullmatch(
                    r"\s*-?[\d.,]*\s*(\\[a-zA-Z]+|[a-z]{2})?\s*", t[j + 1 : e]
                ):
                    node.args.append(self.mk(Arg, j, e + 1, spec="o", inner_start=j + 1, inner_end=e))
                    j = e + 1
                node.end = j
                node.children = list(node.args)
                for a in node.args:
                    a.parent = node
            return node
        name, j = m[0], m.end()
        if name == "makeatletter":
            self.at = True
        elif name == "makeatother":
            self.at = False
        elif name == "ExplSyntaxOn":
            self.expl = True
        elif name == "ExplSyntaxOff":
            self.expl = False
        if raw:
            return self.mk(Macro, i, j, name=name, args=[])
        if name == "begin" and (em := _ENVNAME.match(t, j, stop)):
            if self.depth < MAX_DEPTH:
                return self.environment(i, em[1], em.end(), stop, mode)
            return self.mk(Macro, i, em.end(), name="begin", args=[])
        if name in self.alias and self.depth < MAX_DEPTH:
            env, opens = self.alias[name]
            if opens:
                return self.environment(i, env, j, stop, mode, alias=True)
            if ("env", env) in self.open and self.open[-1] == ("env", env):
                self._alias_end = j
                return None
        if name in ("verb", "lstinline", "mintinline"):
            return self.verb(i, name, j, stop)
        spec = self.macros.get(name)
        if spec == "D":
            return self.tex_def(i, name, j, stop)
        if not spec:
            return self.mk(Macro, i, j, name=name, args=[])
        args, e = self.args(spec, j, stop, "text" if name in specs.TEXT_ARGS else mode)
        node = self.mk(Macro, i, e, list(args), name=name, args=args)
        self.learn(node)
        return node

    def args(self, spec: str, j: int, stop: int, mode: str) -> tuple[list[Arg], int]:
        t = self.t
        out: list[Arg] = []
        if self.depth >= MAX_DEPTH:
            return out, j
        for s in spec:
            k = self.skip_ws(j)
            if k < 0 or k >= stop:
                if s in "so":
                    continue
                break
            c = t[k]
            if s == "s":
                if c == "*":
                    out.append(self.mk(Arg, k, k + 1, spec="s", inner_start=k, inner_end=k + 1))
                    j = k + 1
            elif s == "o":
                if c == "[" and (e := self.match_bracket(k)) > 0 and e < stop:
                    self.depth += 1
                    ch, _, _ = self.nodes(k + 1, e, "", mode)
                    self.depth -= 1
                    out.append(self.mk(Arg, k, e + 1, ch, spec="o", inner_start=k + 1, inner_end=e))
                    j = e + 1
            elif c == "{":
                if s == "u":
                    e = self.raw_group(k)
                    if e < 0 or e > stop:
                        self.issue("Opening brace { is never closed", k, "open-brace")
                        break
                    out.append(self.mk(Arg, k, e, spec="u", inner_start=k + 1, inner_end=e - 1))
                    j = e
                else:
                    a = self.group(k, stop, mode, s == "d", Arg, spec=s)
                    out.append(a)
                    j = a.end
            elif s in "md":
                # A single token: \frac12, \newcommand\foo
                if c in "}]$&%":
                    break
                if c == "\\":
                    m = (_NAME_AT if self.at else _NAME).match(t, k + 1, stop)
                    e = m.end() if m else min(k + 2, stop)
                    ch = [self.mk(Macro, k, e, name=t[k + 1 : e], args=[])]
                elif mode == "math" or s == "d":
                    e, ch = k + 1, []
                else:
                    break  # in text, "\section Foo" is far more often a typing pause
                out.append(self.mk(Arg, k, e, ch, spec=s, inner_start=k, inner_end=e))
                j = e
            else:
                break
        return out, j

    def verb(self, i: int, name: str, j: int, stop: int) -> Node:
        t = self.t
        if t[j : j + 1] == "*":
            j += 1
        if name != "verb":
            if t[j : j + 1] == "[" and (e := self.match_bracket(j)) > 0:
                j = e + 1
            if name == "mintinline" and t[j : j + 1] == "{":
                j = max(self.raw_group(j), j)
        d = t[j : j + 1]
        if d == "{" and name != "verb":
            e = self.raw_group(j)
            return self.mk(Verb, i, e if 0 < e <= stop else j)
        e = t.find(d, j + 1, stop) if d and not d.isspace() else -1
        nl = t.find("\n", j, stop)
        if e < 0 or (0 <= nl < e):
            self.issue(f"\\{name} is not closed on the same line", i, "open-verb")
            return self.mk(Verb, i, j)
        return self.mk(Verb, i, e + 1)

    def tex_def(self, i: int, name: str, j: int, stop: int) -> Node:
        t = self.t
        k = self.skip_ws(j)
        m = re.compile(r"\\([a-zA-Z@:_]+|.)").match(t, k, stop) if k >= 0 else None
        if not m:
            return self.mk(Macro, i, j, name=name, args=[])
        b = t.find("{", m.end(), stop)
        if b < 0 or _BLANK.search(t, m.end(), b):
            return self.mk(Macro, i, m.end(), name=name, args=[])
        a0 = self.mk(Arg, m.start(), m.end(), spec="m", inner_start=m.start(), inner_end=m.end())
        body = self.group(b, stop, "text", True, Arg, spec="d")
        node = self.mk(Macro, i, body.end, [a0, body], name=name, args=[a0, body])
        params = t[m.end() : b]
        self.define(m[1], params.count("#"), body.inner, node, name)
        return node

    def define(self, name: str, nargs: int, body: str, node: Node, how: str, optional: bool = False) -> None:
        self.doc.defs[name] = MacroDef(name, nargs, body, node.start, node.end, how, optional)
        if mb := _ALIAS_B.match(body):
            self.alias[name] = (mb[1], True)
        elif me := _ALIAS_E.match(body):
            self.alias[name] = (me[1], False)
        elif how != "def" or "#" in body or nargs:
            self.macros[name] = ("o" if optional else "") + "m" * (nargs - (1 if optional else 0))
        else:
            self.macros[name] = ""

    def learn(self, node: Macro) -> None:
        """Remember commands and environments the document defines."""
        n, a = node.name, node.mand
        if n in ("newcommand", "renewcommand", "providecommand", "DeclareRobustCommand") and len(a) >= 2:
            name = a[0].inner.strip().lstrip("\\")
            o = node.opt
            try:
                nargs = int(o[0].inner) if o else 0
            except ValueError:
                nargs = 0
            self.define(name, nargs, a[1].inner, node, n, len(o) > 1)
        elif n == "DeclareMathOperator" and len(a) >= 2:
            self.define(a[0].inner.strip().lstrip("\\"), 0, a[1].inner, node, n)
        elif n.endswith("DocumentCommand") and len(a) >= 3:
            sp = re.sub(r"\{[^{}]*\}", "", a[1].inner)
            letters = "".join("s" if c == "s" else "o" if c in "oO" else "m" if c == "m" else "" for c in sp)
            name = a[0].inner.strip().lstrip("\\")
            self.define(name, len(letters), a[2].inner, node, n)
            if name not in self.alias:
                self.macros[name] = letters
        elif n in ("newenvironment", "renewenvironment") and a:
            name = a[0].inner.strip()
            o = node.opt
            try:
                nargs = int(o[0].inner) if o else 0
            except ValueError:
                nargs = 0
            self.doc.env_defs[name] = (node.start, node.end)
            self.envs[name] = ("o" if len(o) > 1 else "") + "m" * (nargs - (1 if len(o) > 1 else 0))
        elif n in ("newtheorem", "spnewtheorem") and a:
            self.doc.theorems[a[0].inner.strip()] = (node.start, node.end)
            self.envs[a[0].inner.strip()] = "o"

    def environment(self, i: int, name: str, j: int, stop: int, mode: str, alias: bool = False) -> Env:
        t = self.t
        spec = self.envs.get(name, "")
        args, e = self.args(spec, j, stop, "text") if spec else ([], j)
        if name in specs.VERBATIM:
            k = t.find(f"\\end{{{name}}}", e, stop)
            closed = k >= 0
            if not closed:
                self.issue(f"\\begin{{{name}}} is never closed", i, "open-env")
                k = stop
            end = k + len(name) + 6 if closed else k
            return self.mk(Env, i, end, list(args), name=name, args=args, body_start=e, body_end=k, closed=closed)
        inner = "math" if name in specs.MATH_ENVS or (name in specs.INNER_MATH and mode == "math") else "text"
        if mode == "math" and name not in ("tabular", "tikzpicture", "minipage"):
            inner = "math"
        self.depth += 1
        self.open.append(("env", name))
        self._alias_end = -1
        ch, k, ok = self.nodes(e, stop, "env:" + name, inner)
        self.open.pop()
        self.depth -= 1
        end = k
        if ok:
            if self._alias_end >= 0 and not t.startswith("\\end", k):
                end = self._alias_end
            else:
                m = _ENVNAME.match(t, k + 4)
                end = m.end() if m else self._alias_end
            self._alias_end = -1
        else:
            self.issue(f"\\begin{{{name}}} is never closed", i, "open-env")
        return self.mk(Env, i, end, [*args, *ch], name=name, args=args, body_start=e, body_end=k, closed=ok)


def parse(text: str, *, package: bool = False, macros: dict[str, str] | None = None,
          envs: dict[str, str] | None = None, aliases: dict[str, tuple[str, bool]] | None = None) -> Document:
    p = Parser(text, package=package, macros=macros, envs=envs, aliases=aliases)
    p.doc.children, _, _ = p.nodes(0, len(text), "", "text")
    p.doc.parser_state = (p.macros, p.envs, p.alias)  # reused for the files this one inputs
    return p.doc


def parse_body(text: str, like: Document) -> Document:
    """Parse a fragment using the commands another document defines."""
    m, e, a = like.parser_state
    return parse(text, macros=m, envs=e, aliases=a)


_LIG = {"---": "—", "--": "–", "``": "“", "''": "”", "~": " "}
_ACC = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307",
        "c": "\u0327", "v": "\u030c", "u": "\u0306", "H": "\u030b", "k": "\u0328", "r": "\u030a", "d": "\u0323", "b": "\u0331"}
_SYM = {"ss": "ß", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å",
        "i": "ı", "j": "ȷ", "&": "&", "%": "%", "$": "$", "#": "#", "_": "_", "{": "{", "}": "}", " ": " ", ",": " ", "\\": " ",
        "textendash": "–", "textemdash": "—", "ldots": "…", "dots": "…", "LaTeX": "LaTeX", "TeX": "TeX", "quad": " ", "qquad": " ",
        "newline": " ", "and": " ", "S": "§", "textregistered": "®", "texttrademark": "™", "textbackslash": "\\", "-": "", "/": "",
        "textasciitilde": "~", "copyright": "©", "pounds": "£", "dag": "†", "ddag": "‡", "par": "\n\n"}
_DROP = {"label", "vspace", "hspace", "thanks", "cite", "citep", "citet", "ref", "eqref", "index", "color", "includegraphics", "footnotemark",
         "input", "include", "bibliography", "bibliographystyle", "setlength", "vskip", "hskip", "pagestyle", "cref", "Cref", "autoref"}


def to_plain(nodes: list[Node] | str, drop: set[str] | None = None, math: str = "source") -> str:
    """Readable text of a fragment. ``math``: source, or a replacement string."""
    import unicodedata

    if isinstance(nodes, str):
        nodes = parse(nodes).children
    drop = _DROP if drop is None else drop
    out: list[str] = []

    def go(ns: list[Node]) -> None:
        i = 0
        while i < len(ns):
            n = ns[i]
            i += 1
            if isinstance(n, Text):
                s = n.src
                for a, b in _LIG.items():
                    s = s.replace(a, b)
                out.append(s.replace("`", "‘").replace("'", "’"))
            elif isinstance(n, Par):
                out.append("\n\n")
            elif isinstance(n, Math):
                out.append(n.inner if math == "source" else math)
            elif isinstance(n, Macro):
                if n.name in _ACC and i < len(ns) or n.name in _ACC and n.args:
                    if i < len(ns) and isinstance(ns[i], Group):
                        base = to_plain(ns[i].children, drop, math)
                        i += 1
                    elif i < len(ns) and isinstance(ns[i], Macro) and ns[i].name in ("i", "j"):
                        base = ns[i].name
                        i += 1
                    elif i < len(ns) and isinstance(ns[i], Text) and ns[i].src.strip():
                        s = ns[i].src.lstrip()
                        base, rest = s[0], s[1:]
                        out.append(unicodedata.normalize("NFC", base + _ACC[n.name]))
                        out.append(rest)
                        i += 1
                        continue
                    else:
                        base = ""
                    if base:
                        out.append(unicodedata.normalize("NFC", base[0] + _ACC[n.name]) + base[1:])
                elif n.name in _SYM:
                    out.append(_SYM[n.name])
                    if n.name.isalpha() and i < len(ns) and isinstance(ns[i], Text) and ns[i].src[:1] == " " and n.name not in ("ldots", "dots"):
                        out.append(ns[i].src[1:])
                        i += 1
                elif n.name in drop:
                    pass
                else:
                    for a in n.mand:
                        go(a.children)
            elif isinstance(n, (Group, Env)):
                skip = set(map(id, n.args)) if isinstance(n, Env) else set()
                go([c for c in n.children if id(c) not in skip])
            elif isinstance(n, Verb):
                out.append(n.src)

    go(nodes)
    return "".join(out)
