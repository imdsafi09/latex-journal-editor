"""Drawing and editing formulas without running LaTeX."""

from __future__ import annotations

import atexit
import copy
import re
from dataclasses import dataclass, field
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from ..latex import symbols as S
from ..latex.mathtree import (
    MATRICES,
    Equation,
    Fence,
    Frac,
    Group,
    Item,
    Matrix,
    Raw,
    Row,
    Script,
    Sqrt,
    Style,
    Sym,
    Words,
    parse_math,
)
from . import theme


# -- boxes ----------------------------------------------------------------------
@dataclass
class Box:
    w: float
    a: float  # above the baseline
    d: float  # below
    draw: list = field(default_factory=list)  # (kind, x, y, ...) relative to the baseline start
    rows: list = field(default_factory=list)  # (Row, x, y, Box, stops)


@lru_cache(maxsize=1)
def families() -> tuple[str, str]:
    have = set(QFontDatabase.families())
    m = next((f for f in ("Cambria Math", "STIX Two Math", "Latin Modern Math", "DejaVu Math TeX Gyre") if f in have), "serif")
    t = next((f for f in ("Cambria", "STIX Two Text", "Times New Roman") if f in have), "serif")
    return m, t


@lru_cache(maxsize=256)
def font(px: float, italic: bool = False, bold: bool = False, kind: str = "") -> QFont:
    m, t = families()
    f = QFont({"sans": "Segoe UI", "mono": "Consolas"}.get(kind, t if kind != "sym" else m))
    f.setPixelSize(max(4, round(px)))
    f.setItalic(italic)
    f.setBold(bold)
    return f


@lru_cache(maxsize=256)
def metrics(px: float, italic: bool, bold: bool, kind: str) -> QFontMetricsF:
    return QFontMetricsF(font(px, italic, bold, kind))


# Fonts that outlive the QApplication crash the interpreter when it shuts down
atexit.register(font.cache_clear)
atexit.register(metrics.cache_clear)


_BB = {c: chr(0x1D538 + ord(c) - 65) for c in "ABDEFGIJKLMOSTUVWXY"} | dict(zip("CHNPQRZ", "ℂℍℕℙℚℝℤ", strict=True))
_CAL = {c: chr(0x1D49C + ord(c) - 65) for c in "ACDGJKNOPQSTUVWXYZ"} | dict(zip("BEFHILMR", "ℬℰℱℋℐℒℳℛ", strict=True))
_FRAK = {c: chr(0x1D504 + ord(c) - 65) for c in "ABDEFGJKLMNOPQSTUVWXY"} | dict(zip("CHIRZ", "ℭℌℑℜℨ", strict=True)) | {c: chr(0x1D51E + ord(c) - 97) for c in "abcdefghijklmnopqrstuvwxyz"}
_BIN = set("+-=<>*/") | {S.CHAR[c] for k in ("Operators", "Relations", "Arrows") for c in S.CATEGORIES[k]}
_UPRIGHT_GREEK = set("ΓΔΘΛΞΠΣΥΦΨΩ")


class Layout:
    """Turns a math tree into boxes. ``macros`` are the document's own commands."""

    def __init__(self, px: float, macros: dict[str, tuple[int, str]] | None = None, display: bool = True, show_empty: bool = False):
        self.px, self.macros, self.display, self.show_empty = px, macros or {}, display, show_empty
        self.style = ""
        self.depth = 0

    def text(self, s: str, px: float, italic=False, bold=False, kind="", pad: float = 0) -> Box:
        m = metrics(px, italic, bold, kind)
        r = m.tightBoundingRect(s)
        return Box(m.horizontalAdvance(s) + 2 * pad, max(-r.top(), px * 0.2), max(r.bottom(), 0), [("t", pad, 0.0, s, (px, italic, bold, kind))])

    def put(self, out: Box, b: Box, x: float, y: float) -> None:
        out.draw += [(k, dx + x, dy + y, *rest) for k, dx, dy, *rest in b.draw]
        out.rows += [(r, rx + x, ry + y, rb, st) for r, rx, ry, rb, st in b.rows]

    def row(self, r: Row, px: float, script: bool = False) -> Box:
        out, x, stops = Box(0, px * 0.45, 0), 0.0, [0.0]
        for i, it in enumerate(r.items):
            b = self.item(it, px, script, i == 0 or isinstance(r.items[i - 1], Sym) and _char(r.items[i - 1].t) in _BIN | set("([,"))
            self.put(out, b, x, 0)
            x += b.w
            out.a, out.d = max(out.a, b.a), max(out.d, b.d)
            stops.append(x)
        if not r.items and self.show_empty:
            w = px * 0.55
            out.draw.append(("empty", 0.0, 0.0, w, px * 0.6))
            out.a, x = px * 0.6, w
        out.w = x
        out.rows.append((r, 0.0, 0.0, out, stops))
        return out

    def item(self, it: Item, px: float, script: bool, unary: bool = False) -> Box:
        axis = px * 0.27
        small = max(px * 0.7, self.px * 0.5)
        if isinstance(it, Sym):
            return self.sym(it.t, px, script, unary)
        if isinstance(it, Words):
            return self.text(it.text or " ", px, it.cmd == r"\textit", it.cmd == r"\textbf", {r"\textsf": "sans", r"\texttt": "mono"}.get(it.cmd, ""))
        if isinstance(it, Raw):
            return self.raw(it.t, px, script)
        if isinstance(it, Group):
            return self.row(it.body, px, script)
        if isinstance(it, Style):
            return self.styled(it, px, script)
        if isinstance(it, Frac):
            bare = "binom" in it.cmd
            p = px if it.cmd in (r"\dfrac", r"\cfrac") else small if script or it.cmd == r"\tfrac" else px * (0.92 if self.display else 0.72)
            n, d = self.row(it.num, p, script), self.row(it.den, p, script)
            w = max(n.w, d.w) + px * 0.2
            gap = px * 0.12
            o = Box(w, axis + gap + n.d + n.a, d.a + d.d + gap - axis)
            self.put(o, n, (w - n.w) / 2, -axis - gap - n.d)
            self.put(o, d, (w - d.w) / 2, -axis + gap + d.a)
            if not bare:
                o.draw.append(("line", 0.0, -axis, w, max(1.0, px * 0.05)))
                return self._pad(o, px * 0.06)
            return self.fence("(", ")", o, px)
        if isinstance(it, Sqrt):
            b = self.row(it.body, px, script)
            top, lead = b.a + px * 0.16, px * 0.55
            o = Box(b.w + lead + px * 0.1, top + px * 0.06, b.d + px * 0.04)
            self.put(o, b, lead, 0)
            o.draw.append(("root", 0.0, 0.0, lead, top, o.d, o.w))
            if it.index is not None:
                ix = self.row(it.index, small * 0.8, True)
                sh = max(0.0, ix.w - lead * 0.45)
                q = Box(o.w + sh, max(o.a, top * 0.55 + ix.a + ix.d), o.d)
                self.put(q, o, sh, 0)
                self.put(q, ix, 0, -top * 0.55)
                return q
            return o
        if isinstance(it, Script):
            return self.script(it, px, script, small)
        if isinstance(it, Fence):
            return self.fence(it.left, it.right, self.row(it.body, px, script), px)
        if isinstance(it, Matrix):
            return self.matrix(it, px, script)
        return self.text("?", px)

    @staticmethod
    def _pad(b: Box, p: float) -> Box:
        return Box(b.w + 2 * p, b.a, b.d, [(k, x + p, *r) for k, x, *r in b.draw], [(r, x + p, y, q, s) for r, x, y, q, s in b.rows])

    def sym(self, t: str, px: float, script: bool, unary: bool) -> Box:
        if t in S.SPACES:
            return Box(S.SPACES[t] * px, 0, 0)
        if t in S.FUNCTIONS:
            return self.text(t[1:].replace("limsup", "lim sup").replace("liminf", "lim inf"), px, pad=px * 0.08)
        if t in (r"\displaystyle", r"\textstyle", r"\middle"):
            return Box(0, 0, 0)
        c = _char(t)
        if t in S.BIG_OPS:
            big = px * (1.45 if self.display and not script else 1.1)
            b = self.text(c, big, kind="sym")
            m = metrics(big, False, False, "sym").tightBoundingRect(c)
            sh = -px * 0.27 - (m.top() + m.bottom()) / 2
            k, x, y, *r = b.draw[0]
            return Box(b.w + px * 0.05, -(m.top() + sh), m.bottom() + sh, [(k, x, y + sh, *r)])
        st = self.style
        if c.isalpha() and len(c) == 1:
            if st == r"\mathbb" and c in _BB or st in (r"\mathcal", r"\mathscr") and c in _CAL or st == r"\mathfrak" and c in _FRAK:
                return self.text((_BB if st == r"\mathbb" else _FRAK if st == r"\mathfrak" else _CAL)[c], px, kind="sym")
            up = st in (r"\mathrm", r"\mathbf", r"\mathsf", r"\mathtt", r"\operatorname") or c in _UPRIGHT_GREEK
            return self.text(c, px, not up, st in (r"\mathbf", r"\boldsymbol", r"\bm"), {r"\mathsf": "sans", r"\mathtt": "mono"}.get(st, ""))
        if c.isdigit():
            return self.text(c, px, bold=st in (r"\mathbf", r"\boldsymbol", r"\bm"))
        pad = px * 0.2 if c in _BIN and not script and not (unary and c in "+-±∓") else 0.0
        if c == "-":
            c = "−"
        if c in ",;":
            b = self.text(c, px)
            b.w += px * 0.15
            return b
        return self.text(c, px, kind="sym" if not c.isascii() else "", pad=pad)

    def styled(self, it: Style, px: float, script: bool) -> Box:
        if it.cmd in S.ALPHABETS:
            old, self.style = self.style, it.cmd
            b = self.row(it.body, px, script)
            self.style = old
            return self._pad(b, px * 0.08) if it.cmd == r"\operatorname" else b
        b = self.row(it.body, px, script)
        if it.cmd == r"\underline":
            b.draw.append(("line", 0.0, b.d + px * 0.08, b.w, max(1.0, px * 0.05)))
            b.d += px * 0.14
            return b
        y = -b.a - px * 0.08
        b.draw.append(("accent", 0.0, y, b.w, px, it.cmd))
        b.a += px * 0.26
        return b

    def raw(self, t: str, px: float, script: bool) -> Box:
        m = re.match(r"\\([A-Za-z]+)", t)
        if m and m[1] in self.macros and self.depth < 8:
            n, body = self.macros[m[1]]
            args = re.findall(r"\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}", t[m.end() :])
            if len(args) >= n:
                for i in range(n):
                    body = body.replace(f"#{i + 1}", args[i])
                self.depth += 1
                show, self.show_empty = self.show_empty, False
                b = self.row(parse_math(body), px, script)
                self.show_empty = show
                self.depth -= 1
                b.rows = []
                return b
        if re.match(r"\\(label|nonumber|notag|vspace|hspace|limits|qedhere)", t) or t.startswith("%"):
            return Box(0, 0, 0) if not self.show_empty else self._chip(t.strip(), px)
        if (u := re.match(r"\\(underbrace|overbrace|boxed|mathop|mathbin|mathrel|SI|si|qty|num|unit|phantom|cancel|ensuremath)\{(.*)\}$", t, re.S)):
            b = self.row(parse_math(u[2].replace("}{", r"\,")), px, script)
            b.rows = []
            return b
        return self._chip(t.strip(), px)

    def _chip(self, t: str, px: float) -> Box:
        b = self.text(t if len(t) < 40 else t[:37] + "...", px * 0.62, kind="mono", pad=px * 0.15)
        b.draw.insert(0, ("chip", 0.0, 0.0, b.w, b.a + 2, b.d + 2))
        return b

    def script(self, it: Script, px: float, script: bool, small: float) -> Box:
        b = self.row(it.base, px, script)
        last = it.base.items[-1] if it.base.items else None
        name = last.t if isinstance(last, Sym) else ""
        above = it.limits == r"\limits" or (not it.limits and self.display and not script and (name in S.LIMITS or isinstance(last, Style) and last.cmd == r"\operatorname*"))
        sub = self.row(it.sub, small, True) if it.sub is not None else None
        sup = self.row(it.sup, small, True) if it.sup is not None else None
        if above and len(it.base.items) == 1:
            w = max(x.w for x in (b, sub, sup) if x)
            o = Box(w, b.a, b.d)
            self.put(o, b, (w - b.w) / 2, 0)
            if sup:
                y = -b.a - px * 0.1 - sup.d
                self.put(o, sup, (w - sup.w) / 2, y)
                o.a = -y + sup.a
            if sub:
                y = b.d + px * 0.12 + sub.a
                self.put(o, sub, (w - sub.w) / 2, y)
                o.d = y + sub.d
            return self._pad(o, px * 0.05)
        o = Box(b.w, b.a, b.d)
        self.put(o, b, 0, 0)
        lean = px * 0.08 if name in S.INTEGRALS else px * 0.03
        if sup:
            y = -max(px * 0.38, b.a - small * 0.42)
            if sub:
                y = min(y, -px * 0.42)
            self.put(o, sup, b.w + lean, y)
            o.a = max(o.a, sup.a - y)
        if sub:
            y = max(px * 0.2, b.d + small * 0.12 if b.d > px * 0.25 else 0)
            self.put(o, sub, b.w + (-px * 0.1 if name in S.INTEGRALS else px * 0.02), y)
            o.d = max(o.d, y + sub.d)
        o.w = b.w + max(x.w for x in (sub, sup) if x) + px * 0.06 if sub or sup else b.w
        return o

    def fence(self, left: str, right: str, b: Box, px: float) -> Box:
        axis = px * 0.27
        h = max(b.a - axis, b.d + axis, px * 0.45) + px * 0.1
        lw = 0.0 if left == "." else px * 0.32
        rw = 0.0 if right == "." else px * 0.32
        o = Box(b.w + lw + rw, max(b.a, h + axis), max(b.d, h - axis))
        self.put(o, b, lw, 0)
        for d, x, w, side in ((left, 0.0, lw, "l"), (right, lw + b.w, rw, "r")):
            if w:
                o.draw.append(("fence", x, -axis, w, h, _char(d), side))
        return o

    def matrix(self, it: Matrix, px: float, script: bool) -> Box:
        p = px * (0.75 if it.env == "smallmatrix" or script else 1)
        g = [[self.row(c, p, script) for c in r] for r in it.cells]
        n = max(len(r) for r in g)
        ws = [max((r[j].w for r in g if j < len(r)), default=0) for j in range(n)]
        al = [c for c in re.sub(r"\{[^{}]*\}$|[|@!].*?", lambda m: m[0], it.spec) if c in "lcr"] if it.env == "array" else ["r", "l"] * n if it.env in ("aligned", "split") else ["l"] * n if "cases" in it.env else ["c"] * n
        al += ["c"] * n
        gap = 0 if it.env in ("aligned", "split") else px * 0.7
        o, y = Box(sum(ws) + gap * (n - 1), 0, 0), 0.0
        tops = []
        for r in g:
            a, d = max((x.a for x in r), default=0), max((x.d for x in r), default=0)
            y += a + (px * 0.32 if tops else 0)
            tops.append(y)
            y += d
        mid = y / 2 + px * 0.27
        for r, base in zip(g, tops, strict=True):
            x = 0.0
            for j, c in enumerate(r):
                self.put(o, c, x + {"l": 0, "c": (ws[j] - c.w) / 2, "r": ws[j] - c.w}[al[j]], base - mid)
                x += ws[j] + gap
        o.a, o.d = mid, y - mid
        lf, rt = MATRICES.get(it.env, ("", ""))
        return self.fence(lf or ".", rt or ".", o, px) if lf or rt else o


def _char(t: str) -> str:
    return S.CHAR.get(t, t[1:] if t.startswith("\\") and len(t) == 2 else t)


def paint(p: QPainter, b: Box, x: float, y: float, ink: QColor) -> None:
    """Draw a box with its baseline start at x, y."""
    p.setPen(ink)
    for k, dx, dy, *r in b.draw:
        X, Y = x + dx, y + dy
        if k == "t":
            p.setFont(font(*r[1]))
            p.setPen(ink)
            p.drawText(QPointF(X, Y), r[0])
        elif k == "line":
            p.fillRect(QRectF(X, Y - r[1] / 2, r[0], r[1]), ink)
        elif k == "root":
            lead, top, d, w = r
            q = QPainterPath(QPointF(X + lead * 0.08, Y - top * 0.35 + d))
            q.lineTo(X + lead * 0.3, Y - top * 0.42 + d)
            q.lineTo(X + lead * 0.55, Y + d)
            q.lineTo(X + lead * 0.92, Y - top)
            q.lineTo(X + w, Y - top)
            p.setPen(QPen(ink, max(1.0, lead * 0.1)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(q)
        elif k == "empty":
            p.setPen(QPen(theme.color("accent"), 1, Qt.PenStyle.DotLine))
            p.setBrush(theme.color("select", 70))
            p.drawRect(QRectF(X + 1, Y - r[1], r[0] - 2, r[1]))
        elif k == "chip":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("hover"))
            p.drawRoundedRect(QRectF(X, Y - r[1], r[0], r[1] + r[2]), 3, 3)
        elif k == "accent":
            w, px, cmd = r
            _accent(p, X, Y, w, px, cmd, ink)
        elif k == "fence":
            _fence(p, X, Y, *r, ink)


def _accent(p: QPainter, x: float, y: float, w: float, px: float, cmd: str, ink: QColor) -> None:
    c = x + w / 2 + px * 0.05
    s = min(w, px * 0.45) if "wide" not in cmd and "over" not in cmd else w
    p.setPen(QPen(ink, max(1.0, px * 0.05)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    a, b = c - s / 2, c + s / 2
    if cmd in (r"\bar", r"\overline"):
        p.drawLine(QPointF(a, y), QPointF(b, y))
    elif cmd in (r"\vec", r"\overrightarrow"):
        p.drawLine(QPointF(a, y - 1), QPointF(b, y - 1))
        p.drawPolyline([QPointF(b - px * 0.12, y - 1 - px * 0.07), QPointF(b, y - 1), QPointF(b - px * 0.12, y - 1 + px * 0.07)])
    elif "tilde" in cmd:
        q = QPainterPath(QPointF(a, y))
        q.cubicTo(a + s * 0.3, y - px * 0.18, a + s * 0.7, y + px * 0.12, b, y - px * 0.06)
        p.drawPath(q)
    elif cmd in (r"\dot", r"\ddot", r"\mathring"):
        p.setBrush(ink if cmd != r"\mathring" else Qt.BrushStyle.NoBrush)
        for o in ((0,) if cmd != r"\ddot" else (-px * 0.1, px * 0.1)):
            p.drawEllipse(QPointF(c + o, y - px * 0.03), px * 0.035, px * 0.035)
    elif cmd in (r"\check", r"\breve"):
        p.drawPolyline([QPointF(a, y - px * 0.12), QPointF(c, y), QPointF(b, y - px * 0.12)])
    elif cmd in (r"\acute", r"\grave"):
        d = 1 if cmd == r"\acute" else -1
        p.drawLine(QPointF(c - d * px * 0.08, y), QPointF(c + d * px * 0.08, y - px * 0.14))
    else:
        p.drawPolyline([QPointF(a, y), QPointF(c, y - px * 0.12), QPointF(b, y)])


def _fence(p: QPainter, x: float, y: float, w: float, h: float, c: str, side: str, ink: QColor) -> None:
    p.setPen(QPen(ink, max(1.0, w * 0.16)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    a, b = x + w * 0.22, x + w * 0.78
    if side == "r" and c in "([{⟨⌊⌈" or side == "l" and c in ")]}⟩⌋⌉":
        a, b = b, a  # a reversed bracket, as in ]0,1[
    if c in ")]}⟩⌋⌉":
        a, b = b, a
    t, d, m = y - h, y + h, (a + b) / 2
    q = QPainterPath()
    if c in "()":
        q.moveTo(b, t)
        q.cubicTo(a, t + h * 0.45, a, d - h * 0.45, b, d)
    elif c in "[]⌊⌋⌈⌉":
        q.moveTo(b, t) if c not in "⌊⌋" else q.moveTo(a, t)
        q.lineTo(a, t)
        q.lineTo(a, d)
        if c not in "⌈⌉":
            q.lineTo(b, d)
    elif c in "{}":
        r = min(w * 0.4, h * 0.3)
        q.moveTo(b, t)
        q.quadTo(m, t, m, t + r)
        q.lineTo(m, y - r)
        q.quadTo(m, y, a, y)
        q.quadTo(m, y, m, y + r)
        q.lineTo(m, d - r)
        q.quadTo(m, d, b, d)
    elif c in "⟨⟩":
        q.moveTo(b, t)
        q.lineTo(a, y)
        q.lineTo(b, d)
    elif c in "|∣":
        q.moveTo(m, t)
        q.lineTo(m, d)
    elif c == "‖":
        for u in (m - w * 0.14, m + w * 0.14):
            q.moveTo(u, t)
            q.lineTo(u, d)
    elif c == "/":
        q.moveTo(b, t)
        q.lineTo(a, d)
    else:
        p.drawText(QPointF(x, y + w), c)
    p.drawPath(q)


def macros_of(doc) -> dict[str, tuple[int, str]]:
    """The simple commands a document defines, for display."""
    return {n.lstrip("\\"): (d.nargs, d.body) for n, d in doc.defs.items() if not d.optional and d.nargs <= 9}


def layout_equation(eq: Equation, lay: Layout) -> Box:
    if eq.env == "$" or len(eq.lines) == 1 and len(eq.lines[0]) == 1:
        return lay.row(eq.lines[0][0], lay.px)
    m = Matrix("aligned" if eq.env.rstrip("*") in ("align",) else "gathered", eq.lines)
    return lay.matrix(m, lay.px, False)


def render(src: str | Equation, px: float, macros: dict | None = None, ink: QColor | None = None, dpr: float = 1.0, display: bool = False, number: str = "") -> tuple[QImage, float]:
    """An image of a formula and how far it reaches below the baseline."""
    from ..latex.mathtree import parse_equation

    lay = Layout(px, macros, display)
    b = layout_equation(src, lay) if isinstance(src, Equation) else layout_equation(parse_equation(src), lay) if display else lay.row(parse_math(src), px)
    m = 2.0
    w, h = b.w + 2 * m, b.a + b.d + 2 * m
    img = QImage(max(1, int(w * dpr + 1)), max(1, int(h * dpr + 1)), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    paint(p, b, m, m + b.a, ink or theme.color("text"))
    p.end()
    return img, b.d + m


# -- editor -----------------------------------------------------------------------
class MathEdit(QWidget):
    """A formula that is edited in place."""

    changed = Signal()
    message = Signal(str)

    def __init__(self, macros: dict | None = None, px: float = 30):
        super().__init__()
        self.macros, self.px = macros or {}, px
        self.eq = Equation("equation", [[Row()]], [""], [""])
        self.cur: tuple[Row, int] = (self.eq.lines[0][0], 0)
        self.anchor: int | None = None  # selection start in the same row
        self.typing: str | None = None  # a command being typed after a backslash
        self._undo: list[tuple[Equation, int, int]] = []
        self._redo: list = []
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        self.setAccessibleName("Formula")
        self._lay()

    # -- content --
    def set_equation(self, eq: Equation, keep_undo: bool = False) -> None:
        self.eq = eq
        self.cur = (eq.lines[0][0], len(eq.lines[0][0].items))
        self.anchor = self.typing = None
        if not keep_undo:
            self._undo.clear()
            self._redo.clear()
        self._lay()

    def _all_rows(self) -> list[Row]:
        out: list[Row] = []

        def go(r: Row) -> None:
            out.append(r)
            for it in r.items:
                for x in it.rows():
                    go(x)

        for l in self.eq.lines:
            for c in l:
                go(c)
        return out

    def _snap(self) -> None:
        rows = self._all_rows()
        k = next((i for i, r in enumerate(rows) if r is self.cur[0]), 0)
        self._undo.append((copy.deepcopy(self.eq), k, self.cur[1]))
        del self._undo[:-200]
        self._redo.clear()

    def _restore(self, a: list, b: list) -> None:
        if not a:
            return
        rows = self._all_rows()
        k = next((i for i, r in enumerate(rows) if r is self.cur[0]), 0)
        b.append((copy.deepcopy(self.eq), k, self.cur[1]))
        self.eq, k, i = a.pop()
        rows = self._all_rows()
        r = rows[min(k, len(rows) - 1)]
        self.cur = (r, min(i, len(r.items)))
        self.anchor = self.typing = None
        self._after()

    def undo(self) -> None:
        self._restore(self._undo, self._redo)

    def redo(self) -> None:
        self._restore(self._redo, self._undo)

    def _after(self) -> None:
        self._lay()
        self.changed.emit()

    # -- drawing --
    def _lay(self) -> None:
        self.box = layout_equation(self.eq, Layout(self.px, self.macros, True, True))
        self.setMinimumSize(self.sizeHint())
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(int(self.box.w + 60), int(self.box.a + self.box.d + 50))

    def _origin(self) -> QPointF:
        return QPointF(max(24.0, (self.width() - self.box.w) / 2), (self.height() - self.box.a - self.box.d) / 2 + self.box.a)

    def _where(self, row: Row):
        return next((x for x in self.box.rows if x[0] is row), None)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), theme.color("surface"))
        o = self._origin()
        hit = self._where(self.cur[0])
        if hit:
            _, x, y, b, st = hit
            if self.anchor is not None and self.anchor != self.cur[1]:
                a, z = sorted((self.anchor, self.cur[1]))
                p.fillRect(QRectF(o.x() + x + st[a], o.y() + y - b.a - 2, st[z] - st[a], b.a + b.d + 4), theme.color("select"))
            elif self.hasFocus() and self.cur[0] not in self.eq.lines[0]:
                p.fillRect(QRectF(o.x() + x - 1, o.y() + y - b.a - 1, b.w + 2, b.a + b.d + 2), theme.color("select", 60))
        paint(p, self.box, o.x(), o.y(), theme.color("text"))
        if hit and self.hasFocus():
            _, x, y, b, st = hit
            cx = o.x() + x + st[min(self.cur[1], len(st) - 1)]
            p.fillRect(QRectF(cx - 0.75, o.y() + y - max(b.a, self.px * 0.6) - 2, 1.6, max(b.a, self.px * 0.6) + b.d + 5), theme.color("accent"))
            if self.typing is not None:
                p.setFont(theme.mono(11))
                t = "\\" + self.typing
                r = QRectF(cx, o.y() + y + b.d + 6, p.fontMetrics().horizontalAdvance(t) + 14, 22)
                p.setPen(theme.color("accent"))
                p.setBrush(theme.color("raised"))
                p.drawRoundedRect(r, 3, 3)
                p.setPen(theme.color("text"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, t)
        p.end()

    def mousePressEvent(self, e) -> None:
        q = e.position() - self._origin()
        best = None
        for row, x, y, b, st in self.box.rows:
            if x - 3 <= q.x() <= x + b.w + 3 and y - b.a - 3 <= q.y() <= y + b.d + 3:
                area = (b.w + 6) * (b.a + b.d + 6)
                if best is None or area < best[0]:
                    best = (area, row, x, st)
        if best is None:
            rows = [r for r in self.box.rows if any(r[0] is c for l in self.eq.lines for c in l)]
            r = min(rows, key=lambda r: abs(r[2] - q.y()) * 4 + max(r[1] - q.x(), q.x() - r[1] - r[3].w, 0))
            best = (0, r[0], r[1], r[4])
        _, row, x, st = best
        i = min(range(len(st)), key=lambda k: abs(st[k] + x - q.x()))
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier and row is self.cur[0]:
            self.anchor = self.cur[1] if self.anchor is None else self.anchor
        else:
            self.anchor = i
        self.cur = (row, i)
        self.setFocus()
        self.update()

    def mouseMoveEvent(self, e) -> None:
        hit = self._where(self.cur[0])
        if e.buttons() & Qt.MouseButton.LeftButton and hit:
            qx = e.position().x() - self._origin().x()
            self.cur = (self.cur[0], min(range(len(hit[4])), key=lambda k: abs(hit[4][k] + hit[1] - qx)))
            self.update()

    def focusInEvent(self, e) -> None:
        self.update()

    def focusOutEvent(self, e) -> None:
        self.update()

    def focusNextPrevChild(self, next: bool) -> bool:
        return False  # Tab moves between the slots of the formula

    # -- editing --
    def selection(self) -> tuple[int, int]:
        a = self.cur[1] if self.anchor is None else self.anchor
        return min(a, self.cur[1]), max(a, self.cur[1])

    def _take(self) -> list[Item]:
        r, _ = self.cur
        a, b = self.selection()
        got = r.items[a:b]
        del r.items[a:b]
        self.cur, self.anchor = (r, a), None
        return got

    def insert(self, items: list[Item], enter: bool = True) -> None:
        """Insert items; the selection moves into the first empty slot of a structure."""
        self._snap()
        sel = self._take()
        r, i = self.cur
        r.items[i:i] = items
        self.cur = (r, i + len(items))
        if enter:
            slot = next((s for it in items for s in _slots(it) if not s.items), None)
            if slot is not None:
                slot.items += sel
                nxt = next((s for it in items for s in _slots(it) if not s.items), None) if sel else slot
                self.cur = (nxt, len(nxt.items)) if nxt is not None else self.cur
            elif sel:
                r.items[i:i] = sel
        self._after()

    def insert_tex(self, tex: str) -> None:
        self.insert(parse_math(tex).items)
        self.setFocus()

    def _finish_command(self) -> None:
        t, self.typing = self.typing or "", None
        if not t:
            self.update()
            return
        c = "\\" + t
        args = {**dict.fromkeys((r"\frac", r"\dfrac", r"\tfrac", r"\binom"), "{}{}"), r"\sqrt": "{}", **dict.fromkeys(S.ACCENTS, "{}"), **dict.fromkeys(S.ALPHABETS, "{}")}
        if t in self.macros:
            c += "{}" * self.macros[t][0]
        elif t in MATRICES:
            c = f"\\begin{{{t}}} & \\\\ & \\end{{{t}}}"
        elif t in ("text", "mbox", "textrm"):
            c += "{ }"
        self.insert_tex(c + args.get(c, ""))
        if c[1:].split("{")[0] not in self.macros and isinstance(parse_math(c).items[0] if parse_math(c).items else None, Raw):
            self.message.emit(f"{c} is not a known math command. It is kept as LaTeX.")

    def keyPressEvent(self, e) -> None:
        k, t, r, i = e.key(), e.text(), *self.cur
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        K = Qt.Key
        if e.matches(QKeySequence.StandardKey.Undo):
            return self.undo()
        if e.matches(QKeySequence.StandardKey.Redo):
            return self.redo()
        if e.matches(QKeySequence.StandardKey.Copy) or e.matches(QKeySequence.StandardKey.Cut):
            a, b = self.selection()
            if a != b:
                QApplication.clipboard().setText(Row(r.items[a:b]).tex())
                if e.matches(QKeySequence.StandardKey.Cut):
                    self._snap()
                    self._take()
                    self._after()
            return
        if e.matches(QKeySequence.StandardKey.Paste):
            from ..latex.mathml import paste

            md = QApplication.clipboard().mimeData()
            if md is None:  # another program holds the clipboard
                return
            try:
                s = paste(md.text(), md.html() if md.hasHtml() else "")
            except ValueError as x:
                return self.message.emit(str(x))
            return self.insert_tex(s) if s else None
        if e.matches(QKeySequence.StandardKey.SelectAll):
            self.anchor, self.cur = 0, (r, len(r.items))
            return self.update()
        if self.typing is not None:
            if t.isalpha():
                self.typing += t
                return self.update()
            if k == K.Key_Backspace:
                self.typing = self.typing[:-1] if self.typing else None
                return self.update()
            if k == K.Key_Escape:
                self.typing = None
                return self.update()
            if not self.typing and t and t in "{}%$#&_ ,;:!|\\":
                self.typing = None
                return self.insert_tex("\\" + t) if t != "\\" else self.new_line()
            self._finish_command()
            if k in (K.Key_Space, K.Key_Return, K.Key_Enter, K.Key_Tab):
                return None
            r, i = self.cur
        if k in (K.Key_Left, K.Key_Right):
            if shift:
                self.anchor = i if self.anchor is None else self.anchor
                self.cur = (r, max(0, min(len(r.items), i + (1 if k == K.Key_Right else -1))))
            else:
                self.anchor = None
                self._step(k == K.Key_Right)
            return self.update()
        if k in (K.Key_Up, K.Key_Down):
            self.anchor = None
            self._vertical(k == K.Key_Down)
            return self.update()
        if k in (K.Key_Home, K.Key_End):
            self.anchor = (i if self.anchor is None else self.anchor) if shift else None
            self.cur = (r, 0 if k == K.Key_Home else len(r.items))
            return self.update()
        if k in (K.Key_Tab, K.Key_Backtab):
            rows = [x for x in self._all_rows()]
            j = next(n for n, x in enumerate(rows) if x is r)
            order = rows[j + 1 :] + rows[:j] if k == K.Key_Tab else rows[:j][::-1] + rows[j + 1 :][::-1]
            nxt = next((x for x in order if not x.items), order[0] if order else r)
            self.anchor, self.cur = None, (nxt, len(nxt.items))
            return self.update()
        if k in (K.Key_Backspace, K.Key_Delete):
            return self._delete(k == K.Key_Delete)
        if k in (K.Key_Return, K.Key_Enter):
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return e.ignore()
            return self.new_line()
        if k == K.Key_Escape:
            return e.ignore()
        if not t or not t.isprintable() or e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier) and not e.modifiers() & Qt.KeyboardModifier.GroupSwitchModifier and t.isascii() and t.isalnum():
            return super().keyPressEvent(e)
        self.type(t)

    def inputMethodEvent(self, e) -> None:
        if e.commitString():
            self.type(e.commitString())

    def type(self, t: str) -> None:
        """Handle typed text."""
        r, i = self.cur
        for ch in t:
            if ch == "\\":
                self.typing = ""
                self.update()
            elif ch in "^_":
                self._script(ch)
            elif ch == "/":
                a, b = self.selection()
                if a == b and i > 0 and not (isinstance(r.items[i - 1], Sym) and _char(r.items[i - 1].t) in _BIN):
                    j = i - 1
                    while j > 0 and isinstance(r.items[j], Sym) and r.items[j].t.isdigit() and isinstance(r.items[j - 1], Sym) and r.items[j - 1].t.isdigit():
                        j -= 1
                    self.anchor = j
                self.insert([Frac(Row(), Row())])
            elif ch in "([":
                self.insert([Fence(ch, {"(": ")", "[": "]"}[ch], Row(), True)])
            elif ch in ")]" and self._leave(ch):
                self.update()
            elif ch == "{":
                self.insert([Fence(r"\{", r"\}", Row())])
            elif ch == "}" and self._leave("\\}"):
                self.update()
            elif ch == " ":
                self._step(True)
                self.update()
            elif ch == "&":
                self._ampersand()
            elif ch == "'":
                self._snap()
                last = r.items[i - 1] if i else None
                if isinstance(last, Script) and last.sup is not None:
                    last.sup.items.append(Sym(r"\prime"))
                elif isinstance(last, Script):
                    last.sup = Row([Sym(r"\prime")])
                else:
                    r.items[max(0, i - 1) : i] = [Script(Row([last] if last else []), None, Row([Sym(r"\prime")]))]
                    self.cur = (r, max(i, 1))
                self._after()
            elif ch in "%#$":
                self.insert([Sym("\\" + ch)])
            else:
                c = S.FROM_CHAR.get(ch, ch)
                self.insert(parse_math(c).items or [Sym(c)])
            r, i = self.cur

    def _script(self, ch: str) -> None:
        self._snap()
        sel = self.selection()
        r, i = self.cur
        if sel[0] != sel[1]:
            base = self._take()
            r, i = self.cur
            s = Script(Row([Group(Row(base))] if len(base) > 1 else base))
            r.items.insert(i, s)
        elif i and isinstance(r.items[i - 1], Script) and (r.items[i - 1].sub if ch == "_" else r.items[i - 1].sup) is None:
            s = r.items[i - 1]
        elif i:
            s = Script(Row([r.items[i - 1]]))
            r.items[i - 1] = s
        else:
            s = Script(Row())
            r.items.insert(0, s)
        new = Row()
        if ch == "_":
            s.sub = new
        else:
            s.sup = new
        self.cur, self.anchor = (new, 0), None
        self._after()

    def _parent(self, row: Row):
        """(row that contains the item, index of the item, item) for a nested row."""
        for r in self._all_rows():
            for j, it in enumerate(r.items):
                if any(x is row for x in it.rows()):
                    return r, j, it
        return None

    def _leave(self, close: str) -> bool:
        r = self.cur[0]
        while p := self._parent(r):
            if isinstance(p[2], Fence) and p[2].right == close:
                self.cur, self.anchor = (p[0], p[1] + 1), None
                return True
            r = p[0]
        return False

    def _step(self, fwd: bool) -> None:
        r, i = self.cur
        if fwd and i < len(r.items) or not fwd and i > 0:
            it = r.items[i if fwd else i - 1]
            rows = it.rows()
            if isinstance(it, Script):
                rows = rows[1:] if not it.base.rows_nested() else rows
            if rows:
                t = rows[0 if fwd else -1]
                self.cur = (t, 0 if fwd else len(t.items))
            else:
                self.cur = (r, i + (1 if fwd else -1))
            return
        if p := self._parent(r):
            rows = p[2].rows()
            k = next(n for n, x in enumerate(rows) if x is r) + (1 if fwd else -1)
            if 0 <= k < len(rows) and not (isinstance(p[2], Script) and k == 0):
                self.cur = (rows[k], 0 if fwd else len(rows[k].items))
            else:
                self.cur = (p[0], p[1] + (1 if fwd else 0))
            return
        cells = [c for l in self.eq.lines for c in l]
        k = next((n for n, x in enumerate(cells) if x is r), 0) + (1 if fwd else -1)
        if 0 <= k < len(cells):
            self.cur = (cells[k], 0 if fwd else len(cells[k].items))

    def _vertical(self, down: bool) -> None:
        h = self._where(self.cur[0])
        if not h:
            return
        x, y = h[1] + h[4][min(self.cur[1], len(h[4]) - 1)], h[2]
        best = None
        for row, rx, ry, b, st in self.box.rows:
            if (ry - y > 2) != down or abs(ry - y) <= 2 or row is self.cur[0]:
                continue
            d = abs(ry - y) + 3 * max(rx - x, x - rx - b.w, 0)
            if best is None or d < best[0]:
                best = (d, row, min(range(len(st)), key=lambda k: abs(st[k] + rx - x)))
        if best:
            self.cur = (best[1], best[2])

    def _delete(self, fwd: bool) -> None:
        r, i = self.cur
        a, b = self.selection()
        if a != b:
            self._snap()
            self._take()
            return self._after()
        if fwd and i < len(r.items) or not fwd and i > 0:
            j = i if fwd else i - 1
            it = r.items[j]
            if any(x.items for x in it.rows()) and not isinstance(it, Script):  # a filled structure is selected first
                self.anchor, self.cur = j, (r, j + 1)
                return self.update()
            self._snap()
            if isinstance(it, Script):
                # Take the scripts away before the base
                if it.sup is not None:
                    it.sup = None
                else:
                    it.sub = None
                if it.sub is None and it.sup is None:
                    r.items[j : j + 1] = it.base.items
                    self.cur = (r, j + len(it.base.items))
            else:
                del r.items[j]
                self.cur = (r, j)
            return self._after()
        if fwd:
            return None
        if p := self._parent(r):
            self._snap()
            it = p[2]
            if isinstance(it, Script) and not r.items:
                if it.sub is r:
                    it.sub = None
                elif it.sup is r:
                    it.sup = None
                if it.sub is None and it.sup is None:
                    p[0].items[p[1] : p[1] + 1] = it.base.items
                self.cur = (p[0], p[1] + 1 if not it.base.items else p[1] + len(it.base.items))
            elif isinstance(it, Matrix):
                self.cur = (p[0], p[1])
            else:  # remove the structure, keep its content
                inner = [x for q in it.rows() for x in q.items]
                p[0].items[p[1] : p[1] + 1] = inner
                self.cur = (p[0], p[1])
            return self._after()
        for li, l in enumerate(self.eq.lines):
            for ci, c in enumerate(l):
                if c is r and (li or ci):
                    self._snap()
                    if ci:
                        prev = l[ci - 1]
                        n = len(prev.items)
                        prev.items += r.items
                        del l[ci]
                    else:
                        prev = self.eq.lines[li - 1][-1]
                        n = len(prev.items)
                        prev.items += r.items
                        self.eq.lines[li - 1] += l[1:]
                        del self.eq.lines[li]
                        for x in (self.eq.labels, self.eq.tags):
                            if li < len(x):
                                gone = x.pop(li)
                                x[li - 1] = x[li - 1] or gone
                        if len(self.eq.lines) == 1 and len(self.eq.lines[0]) == 1 and self.eq.env.rstrip("*") in ("align", "gather"):
                            self.eq.env = "equation" + ("*" if self.eq.env.endswith("*") else "")
                    self.cur = (prev, n)
                    return self._after()
        return None

    def _matrix_at(self):
        r = self.cur[0]
        while p := self._parent(r):
            if isinstance(p[2], Matrix):
                return p[2], r
            r = p[0]
        return None

    def new_line(self) -> None:
        """A new line of the formula, or a new row of the matrix around the cursor."""
        self._snap()
        if m := self._matrix_at():
            mat, cell = m
            k = next(n for n, l in enumerate(mat.cells) if any(c is cell for c in l))
            mat.cells.insert(k + 1, [Row() for _ in mat.cells[k]])
            if len(mat.seps) > k:
                mat.seps.insert(k, r"\\")
            self.cur = (mat.cells[k + 1][0], 0)
            return self._after()
        if self.eq.env == "$":
            self._undo.pop()
            return self.message.emit("An inline formula has one line. Choose a display type for more lines.")
        r, i = self.cur
        k = next((n for n, l in enumerate(self.eq.lines) if any(c is r for c in l)), None)
        if k is None:
            self._undo.pop()
            return self.message.emit("Move out of the fraction or bracket to start a new line.")
        if self.eq.env.rstrip("*") in ("equation", "\\["):
            self.eq.env = {"equation": "align", "equation*": "align*", "\\[": "align*"}[self.eq.env]
        new = Row(r.items[i:])
        del r.items[i:]
        ci = next(n for n, c in enumerate(self.eq.lines[k]) if c is r)
        rest = self.eq.lines[k][ci + 1 :]
        del self.eq.lines[k][ci + 1 :]
        self.eq.lines.insert(k + 1, [new, *rest])
        n = len(self.eq.lines) - 1
        for x in (self.eq.labels, self.eq.tags):
            x += [""] * (n - len(x))
            x.insert(k + 1, "")
        self.cur, self.anchor = (new, 0), None
        self._after()

    def _ampersand(self) -> None:
        self._snap()
        if m := self._matrix_at():
            mat, cell = m
            k = next(j for l in mat.cells for j, c in enumerate(l) if c is cell)
            for l in mat.cells:
                l.insert(k + 1, Row())
            row = next(l for l in mat.cells if any(c is cell for c in l))
            self.cur = (row[k + 1], 0)
            return self._after()
        r, i = self.cur
        for l in self.eq.lines:
            for ci, c in enumerate(l):
                if c is r:
                    if self.eq.env.rstrip("*") not in ("align",):
                        self.eq.env = "align*" if self.eq.env.endswith("*") or self.eq.env in ("\\[", "$") else "align"
                    new = Row(r.items[i:])
                    del r.items[i:]
                    l.insert(ci + 1, new)
                    self.cur = (new, 0)
                    return self._after()
        self._undo.pop()
        return None

    def matrix_op(self, op: str) -> None:
        m = self._matrix_at()
        if not m:
            return self.message.emit("Put the cursor in a matrix first.")
        mat, cell = m
        ri = next(n for n, l in enumerate(mat.cells) if any(c is cell for c in l))
        ci = next(n for n, c in enumerate(mat.cells[ri]) if c is cell)
        if op == "row+":
            return self.new_line()
        if op == "col+":
            return self._ampersand()
        self._snap()
        if op == "row-" and len(mat.cells) > 1:
            del mat.cells[ri]
            if ri < len(mat.seps):
                del mat.seps[ri]
        elif op == "col-" and len(mat.cells[0]) > 1:
            for l in mat.cells:
                del l[ci]
        self.cur = (mat.cells[min(ri, len(mat.cells) - 1)][min(ci, len(mat.cells[0]) - 1)], 0)
        self._after()


def _slots(it: Item) -> list[Row]:
    out = []
    for r in it.rows():
        out.append(r)
        for x in r.items:
            out += _slots(x)
    return out


def _nested(self: Row) -> bool:
    return any(it.rows() for it in self.items)


Row.rows_nested = _nested


def scroller(m: MathEdit) -> QScrollArea:
    s = QScrollArea()
    s.setWidget(m)
    s.setWidgetResizable(True)
    s.setMinimumHeight(150)
    return s
