"""The visual editor: shows latex.visual blocks and turns keys into source edits."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, QRect, QRectF, QSizeF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QKeySequence,
    QPainter,
    QPixmap,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextImageFormat,
    QTextOption,
)
from PySide6.QtWidgets import QApplication, QLineEdit, QTextEdit, QToolTip

from ..latex import complete as cp
from ..latex import visual as V
from ..latex.edits import Edit
from ..latex.parser import Document, parse, parse_body, to_plain
from ..tables.model import Unsupported, from_latex
from . import mathview, theme
from .editor import apply_edits, doc_text

MIME = "application/x-lje-latex"


def _u(s: str) -> int:
    return len(s) + sum(c > "\uffff" for c in s)


class CommandLine(QLineEdit):
    """A small box for one LaTeX command, opened with the backslash key."""

    done = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Popup)
        self.setFont(theme.mono(11))
        self.setMinimumWidth(260)
        self.setAccessibleName("LaTeX command")
        from PySide6.QtWidgets import QCompleter

        c = QCompleter([x.label for x in cp.commands()], self)
        c.setMaxVisibleItems(9)
        self.setCompleter(c)
        self.returnPressed.connect(self._go)

    def _go(self) -> None:
        s = self.text()
        self.close()
        if s not in ("", "\\"):
            self.done.emit(s)


class VisualEdit(QTextEdit):
    edit = Signal(str, int, int)  # kind, start and end in the source: double click or Enter on an object
    math_wanted = Signal(bool)
    refused = Signal(str)
    moved = Signal()  # caret moved

    def __init__(self, source: QTextDocument, settings, path: Path | None = None, project=None):
        super().__init__()
        self.setObjectName("visual")
        self.src, self.settings, self.path, self.project = source, settings, path, project
        self.segs: list[V.Seg] = []
        self.sigs: list[tuple] = []
        self.text_ = ""
        self.doc: Document = parse("")
        self.labels: dict[str, str] = {}
        self.cites: dict[str, str] = {}
        self.blank = self.pin = -1
        self.busy = False
        self.live = False
        self.marks: list[tuple[int, int, str]] = []
        d = QTextDocument(self)
        d.setUndoRedoEnabled(False)
        d.setDocumentMargin(0)
        self.setDocument(d)
        self.setAccessibleName("Visual editor")
        self.setAcceptRichText(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setCursorWidth(2)
        self.setMouseTracking(True)
        self.quick: tuple[int, int] | None = None  # block typed in, and by how much the blocks after it have moved
        self.timer = QTimer(self, singleShot=True, interval=140)
        self.timer.timeout.connect(self.refresh)
        source.contentsChange.connect(self._changed)
        self.cursorPositionChanged.connect(self._moved)
        self.line = CommandLine(self)
        self.line.done.connect(self.insert_latex)

    # -- projection --
    def set_live(self, on: bool) -> None:
        self.live = on
        if on:
            self.refresh()

    def _changed(self, *_) -> None:
        if self.live and not self.busy:
            self.blank = -1
            self.timer.start()

    def _parse(self, t: str) -> Document:
        """Included files use the commands that the main file defines."""
        main = self.project.main if self.project else None
        if main and self.path:
            try:
                if self.project.text(self.path) == t:  # the same result that the other panels use
                    return self.project.parsed(self.path)[0]
                if self.path != main:
                    return parse_body(t, self.project.parsed(main)[0])
            except OSError:
                pass
        return parse(t)

    def restyle(self) -> None:
        self.sigs = []
        self.refresh()

    def px(self) -> float:
        return self.settings.get("visual.font_size", 12.5) * self.logicalDpiY() / 72

    def refresh(self) -> None:
        self.timer.stop()
        caret = None
        if self.segs:
            k, i = self.place()
            caret = V.source_pos(self.segs[k], i) if self.segs[k].editable else self.segs[k].start
            if self.quick and k > self.quick[0]:
                caret += self.quick[1]
        quick, self.quick = self.quick, None
        t = doc_text(self.src)
        if not quick and t == self.text_ and self.sigs and self.blank < 0 and not any(s.info.get("blank") for s in self.segs):
            return
        if t != self.text_:
            self.pin = -1  # an undo can make the text shorter than the old position
        self.text_ = t
        self.doc = self._parse(t)
        self.segs = V.project(self.doc, self.labels, self.cites, self.blank)
        if not self.segs:
            self.segs = [V.Seg("para", 0, 0, 0)]
        new = [(*s.sig(t), self.segs[n - 1].role == s.role if n and s.role else False) for n, s in enumerate(self.segs)]
        old = self.sigs
        a = 0
        while a < min(len(old), len(new)) and old[a] == new[a]:
            a += 1
        b = 0
        while b < min(len(old), len(new)) - a and old[-1 - b] == new[-1 - b]:
            b += 1
        if a == len(old) == len(new):
            return
        was, self.busy = self.busy, True
        self.blockSignals(True)
        try:
            if old and (len(old) - a - b == 0 or len(new) - a - b == 0):
                if a:
                    a -= 1
                elif b:
                    b -= 1
            d = self.document()
            c = QTextCursor(d)
            c.beginEditBlock()
            if old:
                c.setPosition(d.findBlockByNumber(a).position())
                last = d.findBlockByNumber(len(old) - b - 1)
                c.setPosition(last.position() + last.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            else:
                c.select(QTextCursor.SelectionType.Document)
            c.removeSelectedText()
            for j, s in enumerate(self.segs[a : len(new) - b]):
                if j:
                    c.insertBlock()
                n = a + j
                self._render(c, s, bool(s.role) and (n == 0 or self.segs[n - 1].role != s.role) and s.role not in ("center", "right", "quote"))
            c.endEditBlock()
            self.sigs = new
        finally:
            self.blockSignals(False)
            self.busy = was
        if caret is not None and not was:
            self.show_at(caret, scroll=False)
        self.viewport().update()

    # -- drawing blocks --
    def _render(self, c: QTextCursor, s: V.Seg, titled: bool = False) -> None:
        px = self.px()
        b = QTextBlockFormat()
        f = QTextCharFormat()
        ft = QFont(mathview.families()[1])
        size, gap = px, px * 0.55
        A = Qt.AlignmentFlag
        if s.kind == "title":
            size, gap = px * 1.7, px * 0.8
            b.setAlignment(A.AlignHCenter)
        elif s.kind == "heading":
            size = px * {0: 1.7, 1: 1.6, 2: 1.35, 3: 1.18, 4: 1.06}.get(s.level, 1)
            ft.setBold(True)
            ft.setItalic(s.level >= 5)
            b.setTopMargin(size * 0.75)
            gap = size * 0.35
        elif s.kind == "item":
            b.setLeftMargin(px * 1.6 * max(1, s.level))
            gap = px * 0.25
        elif s.kind == "caption":
            size = px * 0.9
            b.setLeftMargin(px * 6)
            b.setRightMargin(px * 2)
            b.setTopMargin(px * 0.3)
        elif s.kind == "raw":
            ft = theme.mono(self.settings.get("editor.font_size"))
            size = QFontMetricsF(ft).height() * 0.78
            b.setBackground(theme.color("panel"))
            f.setForeground(theme.color("env"))
        elif s.kind in ("chip", "figure", "table", "math"):
            b.setAlignment(A.AlignHCenter if s.kind != "chip" else A.AlignLeft)
            if s.kind == "chip":
                ft = QFont("Segoe UI")
                size = px * 0.72
                f.setForeground(theme.color("dim"))
                b.setBackground(theme.color("panel"))
            b.setTopMargin(px * 0.25)
        elif s.role in ("abstract", "keywords", "quote"):
            b.setLeftMargin(px * 2)
            b.setRightMargin(px * 2)
            size = px * 0.95
        if titled:
            b.setTopMargin(px * 1.1)
        if s.role == "center":
            b.setAlignment(A.AlignHCenter)
        elif s.role == "right":
            b.setAlignment(A.AlignRight)
        if s.kind not in ("raw", "chip"):
            b.setLineHeight(118, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        b.setBottomMargin(gap)
        ft.setPixelSize(max(6, round(size)))
        f.setFont(ft)
        if not f.hasProperty(QTextCharFormat.Property.ForegroundBrush):
            f.setForeground(theme.color("text"))
        c.setBlockFormat(b)
        c.setBlockCharFormat(f)
        c.setCharFormat(f)
        if s.kind == "chip":
            c.insertText("  " + re.sub(r"\s+", " ", s.info["title"])[:180], f)
            return
        if s.kind in ("figure", "table", "math"):
            img, depth = self._block_image(s, px)
            self._image(c, img, depth, f)
            return
        run, st = "", None
        for ch in s.chars:
            if ch.atom:
                if run:
                    c.insertText(run, self._fmt(f, st, size))
                    run = ""
                img, depth = self._atom_image(ch, size, self._fmt(f, ch.style, size))
                self._image(c, img, depth, f)
                continue
            if ch.style != st and run:
                c.insertText(run, self._fmt(f, st, size))
                run = ""
            st = ch.style
            run += ch.c
        if run:
            c.insertText(run, self._fmt(f, st, size))

    def _fmt(self, base: QTextCharFormat, style: frozenset, size: float) -> QTextCharFormat:
        f = QTextCharFormat(base)
        if not style:
            return f
        ft = f.font()
        for s in style:
            if s == "b":
                ft.setBold(True)
            elif s == "i":
                ft.setItalic(not base.font().italic())
            elif s == "tt":
                ft.setFamilies([theme.mono().family()])
                ft.setPixelSize(max(6, round(size * 0.88)))
            elif s == "sf":
                ft.setFamilies(["Segoe UI"])
            elif s == "sc":
                ft.setCapitalization(QFont.Capitalization.SmallCaps)
            elif s.startswith("z:"):
                k = {"tiny": 0.5, "scriptsize": 0.7, "footnotesize": 0.8, "small": 0.9, "large": 1.2, "Large": 1.44, "LARGE": 1.73, "huge": 2.07, "Huge": 2.49}[s[2:]]
                ft.setPixelSize(max(6, round(size * k)))
        f.setFont(ft)
        for s in style:
            if s == "u":
                f.setFontUnderline(True)
            elif s == "s":
                f.setFontStrikeOut(True)
            elif s == "sup":
                f.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSuperScript)
            elif s == "sub":
                f.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSubScript)
            elif s == "link":
                f.setForeground(theme.color("accent"))
                f.setFontUnderline(True)
            elif s.startswith("c:"):
                f.setForeground(QColor("#" + s[2:]))
            elif s.startswith("h:"):
                f.setBackground(QColor("#" + s[2:]))
                if theme.name == "dark":
                    f.setForeground(QColor("#17212B"))
        return f

    def _image(self, c: QTextCursor, img: QImage, depth: float, base: QTextCharFormat) -> None:
        """Insert an image so that ``depth`` pixels of it are below the baseline."""
        dpr = img.devicePixelRatio()
        w, h = img.width() / dpr, img.height() / dpr
        ft = QFont(base.font())
        px = ft.pixelSize()
        while QFontMetricsF(ft).descent() < depth and px < 400:
            px += max(1, px // 8)
            ft.setPixelSize(px)
        d = QFontMetricsF(ft).descent()
        pad = d - depth
        if pad > 0.5:
            big = QImage(img.width(), round((h + pad) * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            big.setDevicePixelRatio(dpr)
            big.fill(0)
            p = QPainter(big)
            p.drawImage(0, 0, img)
            p.end()
            img, h = big, h + pad
        name = "g:" + hashlib.md5(bytes(img.constBits())).hexdigest()
        self.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), img)
        f = QTextImageFormat()
        f.setName(name)
        f.setWidth(w)
        f.setHeight(h)
        f.setFont(ft)
        f.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignBaseline)
        c.insertImage(f)

    def _atom_image(self, ch: V.Ch, size: float, f: QTextCharFormat) -> tuple[QImage, float]:
        a = ch.atom
        dpr = self.devicePixelRatioF()
        if a.kind == "math":
            m = re.match(r"\$|\\\(|\\begin\{math\}", a.text)
            inner = a.text[len(m[0]) : -len({"$": "$", "\\(": "\\)"}.get(m[0], "\\end{math}"))] if m else a.text
            img, d = mathview.render(inner, size, mathview.macros_of(self.doc), f.foreground().color(), dpr)
            return (img, d) if img.width() < 4000 else self._chip(a.text, size, "math", dpr)
        if a.kind == "word":
            return self._chip(a.text, size * 1.18, "text", dpr, frame=False, serif=True)
        if a.kind == "image":
            return self._picture([a.text], 160)
        text, role = {"cite": (a.text, "accent"), "ref": (a.text, "accent"), "label": ("#" + a.text, "dim"), "note": ("note", "accent2"), "comment": ("%", "comment"), "link": (a.text, "accent")}.get(a.kind, (a.text, "env"))
        if a.kind in ("cite", "ref", "link"):
            return self._chip(text, size, role, dpr, frame=False, serif=True)
        return self._chip(text, size, role, dpr)

    def _chip(self, text: str, size: float, role: str, dpr: float, frame: bool = True, serif: bool = False) -> tuple[QImage, float]:
        text = " ".join(text.split())
        text = text if len(text) < 70 else text[:67] + "..."
        ft = QFont(mathview.families()[1]) if serif else QFont("Segoe UI") if role != "env" else theme.mono()
        ft.setPixelSize(max(6, round(size if serif else size * 0.7)))
        m = QFontMetricsF(ft)
        pad = 5 if frame else 0.5
        w, h = m.horizontalAdvance(text) + 2 * pad, m.height()
        img = QImage(max(1, int(w * dpr + 1)), max(1, int(h * dpr + 1)), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        if frame:
            p.setPen(theme.color("line"))
            p.setBrush(theme.color("hover"))
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 3, 3)
        p.setPen(theme.color(role))
        p.setFont(ft)
        p.drawText(QRectF(pad, 0, w, h), Qt.AlignmentFlag.AlignVCenter, text)
        p.end()
        return img, m.descent()

    def _room(self) -> float:
        return max(200.0, self.viewport().width() - 4)

    def _block_image(self, s: V.Seg, px: float) -> tuple[QImage, float]:
        src = self.text_[s.start : s.end]
        dpr = self.devicePixelRatioF()
        if s.kind == "math":
            try:
                img, d = mathview.render(src, px * 1.08, mathview.macros_of(self.doc), None, dpr, True)
            except (ValueError, RecursionError):
                return self._chip(src, px, "env", dpr)
            if img.width() / dpr > self._room():
                k = self._room() / (img.width() / dpr)
                img = img.scaledToWidth(int(img.width() * k), Qt.TransformationMode.SmoothTransformation)
                img.setDevicePixelRatio(dpr)
                d *= k
            return img, d
        if s.kind == "figure":
            return self._picture(s.info["images"], self._room() * 0.62)
        try:
            return self._table(from_latex(src), px, dpr), 2
        except (Unsupported, ValueError, IndexError):
            return self._chip("Table: " + src.strip().split("\n")[0] + "  (double-click to edit the source)", px, "env", dpr)

    def _picture(self, names: list[str], width: float) -> tuple[QImage, float]:
        from ..figures.images import thumbnail

        dpr = self.devicePixelRatioF()
        ims = []
        each = max(80, (width - 10 * (min(len(names), 3) - 1)) / min(len(names), 3))
        for n in names:
            p = self.project.resolve_image(n, self.path or self.project.main) if self.project else None
            im = thumbnail(p, int(each * dpr)) if p else None
            if im is None:
                im = QImage(int(each * dpr), int(each * 0.4 * dpr), QImage.Format.Format_ARGB32_Premultiplied)
                im.fill(theme.color("hover"))
                q = QPainter(im)
                q.setPen(theme.color("dim"))
                ft = QFont("Segoe UI")
                ft.setPixelSize(int(12 * dpr))
                q.setFont(ft)
                q.drawText(im.rect().adjusted(8, 8, -8, -8), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, (f"{p.name}: no preview" if p else f"Image not found: {n}"))
                q.end()
            elif im.width() > each * dpr:
                im = im.scaledToWidth(int(each * dpr), Qt.TransformationMode.SmoothTransformation)
            if im.height() > 420 * dpr:
                im = im.scaledToHeight(int(420 * dpr), Qt.TransformationMode.SmoothTransformation)
            ims.append(im)
        rows = [ims[i : i + 3] for i in range(0, len(ims), 3)]
        g = int(10 * dpr)
        W = max(sum(i.width() for i in r) + g * (len(r) - 1) for r in rows)
        H = sum(max(i.height() for i in r) for r in rows) + g * (len(rows) - 1)
        out = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(0)
        q = QPainter(out)
        y = 0
        for r in rows:
            x, h = 0, max(i.height() for i in r)
            for i in r:
                i.setDevicePixelRatio(1)
                q.drawImage(x, y + (h - i.height()) // 2, i)
                x += i.width() + g
            y += h + g
        q.end()
        out.setDevicePixelRatio(dpr)
        return out, 2

    def _table(self, t, px: float, dpr: float) -> QImage:
        ft = QFont(mathview.families()[1])
        ft.setPixelSize(max(6, round(px * 0.92)))
        m = QFontMetricsF(ft)
        shown = [[to_plain(c.text, None).strip()[:60] if not c.covered else "" for c in r] for r in t.cells]
        ws = [max([m.horizontalAdvance(shown[i][j]) for i in range(t.nrows) if t.cells[i][j].colspan == 1] + [px]) + px * 1.2 for j in range(t.ncols)]
        for i, r in enumerate(t.cells):
            for j, c in enumerate(r):
                if c.colspan > 1 and not c.covered:
                    need = m.horizontalAdvance(shown[i][j]) + px * 1.2 - sum(ws[j : j + c.colspan])
                    if need > 0:
                        for k in range(j, min(j + c.colspan, t.ncols)):
                            ws[k] += need / c.colspan
        k = min(1.0, self._room() / sum(ws))
        rh = m.height() * 1.25
        W, H = sum(ws) * k, rh * t.nrows * k + 4
        img = QImage(int(W * dpr + 2), int(H * dpr + 2), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.scale(k, k)
        p.setFont(ft)
        p.setPen(theme.color("text"))
        for i, r in enumerate(t.cells):
            x = 0.0
            for j, c in enumerate(r):
                if not c.covered:
                    w, h = sum(ws[j : j + c.colspan]), rh * c.rowspan
                    al = (c.align or t.cols[j]).strip("|@{}! ")[:1]
                    p.drawText(QRectF(x + px * 0.5, 2 + i * rh, w - px, h), Qt.AlignmentFlag.AlignVCenter | {"c": Qt.AlignmentFlag.AlignHCenter, "r": Qt.AlignmentFlag.AlignRight}.get(al, Qt.AlignmentFlag.AlignLeft), shown[i][j])
                x += ws[j]
        full = sum(ws)
        for i, r in t.rules.items():
            y = 2 + i * rh
            if m2 := re.search(r"\\c(?:mid|l)?(?:rule|ine)[^{]*\{(\d+)-(\d+)\}", r):
                for a, b in re.findall(r"\{(\d+)-(\d+)\}", r):
                    p.fillRect(QRectF(sum(ws[: int(a) - 1]) + 3, y - 0.4, sum(ws[int(a) - 1 : int(b)]) - 6, 0.9), theme.color("text"))
                _ = m2
            elif r.strip():
                p.fillRect(QRectF(0, y - 0.5, full, 1.6 if "top" in r or "bottom" in r else 0.9), theme.color("text"))
        if any("|" in s for s in t.seps):
            x = 0.0
            for j, s in enumerate(t.seps):
                if "|" in s:
                    p.fillRect(QRectF(x, 2, 0.9, rh * t.nrows), theme.color("text"))
                x += ws[j] if j < len(ws) else 0
        p.end()
        return img

    # -- positions --
    def _units(self, s: V.Seg) -> bool:
        return any(c.c > "\uffff" for c in s.chars)

    def _index(self, k: int, off: int) -> int:
        s = self.segs[k]
        if not s.editable or not self._units(s):
            return min(off, len(s.chars)) if s.editable else off
        n = 0
        for i, c in enumerate(s.chars):
            if n >= off:
                return i
            n += _u(c.c)
        return len(s.chars)

    def place(self, pos: int | None = None) -> tuple[int, int]:
        pos = self.textCursor().position() if pos is None else pos
        b = self.document().findBlock(pos)
        k = min(max(0, b.blockNumber()), len(self.segs) - 1)
        return k, self._index(k, pos - b.position())

    def _pos(self, k: int, i: int) -> int:
        b = self.document().findBlockByNumber(k)
        s = self.segs[k]
        off = sum(_u(c.c) for c in s.chars[:i]) if s.editable else 0
        return b.position() + min(off, b.length() - 1)

    def ends(self) -> tuple[tuple[int, int], tuple[int, int]]:
        c = self.textCursor()
        return self.place(c.selectionStart()), self.place(c.selectionEnd())

    def source_selection(self) -> tuple[int, int]:
        self._sync()
        a, b = self.ends()
        if a == b:
            if self.pin >= 0:
                return self.pin, self.pin
            s = self.segs[a[0]]
            p = V.source_pos(s, a[1]) if s.editable else s.end
            return p, p
        return V.selection(self.segs, a, b)

    def show_at(self, p: int, end: int | None = None, scroll: bool = True) -> None:
        """Put the caret, or a selection, at a source position."""
        if not self.segs:
            return
        c = self.textCursor()
        c.setPosition(self._pos(*V.find_pos(self.segs, p)))
        if end is not None and end > p:
            k, i = V.find_pos(self.segs, p)
            s = self.segs[k]
            i = next((n for n, x in enumerate(s.chars) if x.s >= p), i) if s.editable else i
            c.setPosition(self._pos(k, i))
            c.setPosition(self._pos(*V.find_pos(self.segs, end)), QTextCursor.MoveMode.KeepAnchor)
        was, self.busy = self.busy, True
        self.setTextCursor(c)
        self.busy = was
        if scroll:
            r = self.cursorRect()
            if not self.viewport().rect().adjusted(0, 30, 0, -30).contains(r.center()):
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() + r.top() - self.viewport().height() // 3)

    def _moved(self) -> None:
        if self.busy:
            return
        if self.pin >= 0:
            p, self.pin = self.pin, -1
            t = doc_text(self.src)
            if m := re.search(r"\\[a-z]+(\{[0-9A-Fa-z]*\})?\{$", t[max(0, p - 40) : p]):
                if t[p : p + 1] == "}":  # the format was not used
                    a = max(0, p - 40) + m.start()
                    self.busy = True
                    apply_edits(self.src, [Edit(a, p + 1, "")])
                    self.busy = False
                    self.refresh()
        if self.blank >= 0 and not self.segs[self.place()[0]].info.get("blank"):
            self.blank = -1
            QTimer.singleShot(0, self.refresh)
        self.moved.emit()

    # -- edits --
    def run(self, m: V.Move) -> None:
        if m.refused:
            return self.refused.emit(m.refused)
        self.busy = True
        try:
            self.blank = m.blank
            if m.edits:
                apply_edits(self.src, m.edits)
            self.pin = -1
            self.refresh()
            if m.blank >= 0:
                k = next((i for i, s in enumerate(self.segs) if s.info.get("blank")), -1)
                if k >= 0:
                    c = self.textCursor()
                    c.setPosition(self._pos(k, 0))
                    self.setTextCursor(c)
                    self.ensureCursorVisible()
            elif m.caret >= 0:
                self.show_at(m.caret, scroll=False)
                self.ensureCursorVisible()
        finally:
            self.busy = False
        self.moved.emit()
        return None

    def after_change(self, select: tuple[int, int] | None, pin: bool) -> None:
        """The window changed the source; show the result with this selection."""
        self.refresh()
        if select:
            self.show_at(*select)
            if pin and select[0] == select[1]:
                self.pin = select[0]

    def _sync(self) -> None:
        if self.timer.isActive() or doc_text(self.src) != self.text_:
            self.refresh()

    def _type_quickly(self, s: str) -> bool:
        """Plain characters inside plain text: change this block only. The full projection follows after a pause.

        Everything else that uses positions calls _sync first, so it never sees the blocks that have not moved yet."""
        if not s.isalnum() and s not in (" ", ".", ",", ";", ":", "(", ")") or len(s) > 8 or self.pin >= 0 or self.blank >= 0 or not self.live:
            return False
        if self.textCursor().hasSelection() or not self.segs or self.timer.isActive() and not self.quick:
            return False
        t = doc_text(self.src)
        k, i = self.place()
        g = self.segs[k]
        if t != self.text_ or self.quick and self.quick[0] != k or g.kind not in ("para", "item", "heading", "caption") or g.before or g.after or g.info.get("blank") or not 0 < i <= len(g.chars):
            return False
        left = g.chars[i - 1]
        p = left.e
        plain = lambda c: c.isalnum() or c in " .,;:()"
        if left.atom or left.e - left.s != 1 or t[left.s] != left.c or not plain(left.c):
            return False
        if s == " " and (left.c == " " or t[p : p + 1].isspace() or i < len(g.chars) and g.chars[i].c == " "):
            return False
        cur = self.textCursor()
        self.busy = True
        self.blockSignals(True)
        try:
            apply_edits(self.src, [Edit(p, p, s)])
            cur.insertText(s, cur.charFormat())
            self.setTextCursor(cur)
        finally:
            self.blockSignals(False)
            self.busy = False
        n = len(s)
        for c in g.chars[i:]:
            c.s += n
            c.e += n
        g.chars[i:i] = [V.Ch(x, p + j, p + j + 1, left.style, None, left.wraps) for j, x in enumerate(s)]
        g.end += n
        self.text_ = t[:p] + s + t[p:]
        self.sigs[k] = (*g.sig(self.text_), self.sigs[k][-1])
        self.quick = (k, (self.quick[1] if self.quick else 0) + n)
        self.timer.start()
        self.ensureCursorVisible()
        self.moved.emit()
        return True

    def type(self, s: str, latex: bool = False) -> None:
        if not latex and self._type_quickly(s):
            return None
        self._sync()
        a, b = self.ends()
        t = self.text_
        if a != b:
            m = V.delete(t, self.segs, a, b)
            if m.refused:
                return self.refused.emit(m.refused)
            self.src_begin()
            self.run(m)
            a = self.place()
        k, i = a
        if not self.segs[k].editable and i > 0 or self.segs[k].kind in ("math", "figure", "table"):
            # Typing beside an object starts a new paragraph after it
            self.run(V.Move(blank=self.segs[k].end, caret=self.segs[k].end))
            k, i = self.place()
        self.run(V.insert_text(self.text_, self.segs[k], i, s, self.pin, latex))
        self.src_end()
        return None

    _open = 0

    def src_begin(self) -> None:
        """Several changes that one undo takes back."""
        if not self._open:
            self._grp = QTextCursor(self.src)
            self._grp.beginEditBlock()
        self._open += 1

    def src_end(self) -> None:
        if self._open:
            self._grp.endEditBlock()
            self._open = 0

    def insert_latex(self, s: str) -> None:
        self.type(s, True)
        self.setFocus()

    def keyPressEvent(self, e) -> None:
        K, S = Qt.Key, QKeySequence.StandardKey
        t = e.text()
        if e.matches(S.Undo) or e.matches(S.Redo):
            return e.ignore()
        if e.matches(S.Cut):
            self.copy()
            return self._delete()
        if e.matches(S.Copy) or e.matches(S.SelectAll) or e.matches(S.Paste):
            return super().keyPressEvent(e)
        if e.key() in (K.Key_Return, K.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._sync()
            a, b = self.ends()
            if a != b:
                self._delete()
                a = self.place()
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                return self.type(V.BR)
            s = self.segs[a[0]]
            if s.kind in ("math", "figure", "table", "chip") and a[1] == 0:
                return self.edit.emit(s.kind, s.start, s.end)
            return self.run(V.split_in(self.text_, self.segs, *a))
        if e.key() in (K.Key_Backspace, K.Key_Delete):
            self._sync()
            a, b = self.ends()
            if a != b:
                return self._delete()
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                c = self.textCursor()
                c.movePosition(QTextCursor.MoveOperation.PreviousWord if e.key() == K.Key_Backspace else QTextCursor.MoveOperation.NextWord, QTextCursor.MoveMode.KeepAnchor)
                if self.document().findBlock(c.anchor()) == self.document().findBlock(c.position()):
                    self.busy = True
                    self.setTextCursor(c)
                    self.busy = False
                    return self._delete()
            k, i = a
            s = self.segs[k]
            if e.key() == K.Key_Backspace:
                if s.editable and i > 0:
                    return self.run(V.delete(self.text_, self.segs, (k, i - 1), (k, i)))
                if not s.editable and i > 0:
                    return self._pick(k)
                if k and self.segs[k - 1].kind in ("math", "figure", "table") and (s.info.get("blank") or not s.editable or True) and s.kind not in ("item", "heading"):
                    return self._pick(k - 1)
                return self.run(V.join(self.text_, self.segs, k))
            if s.editable and i < len(s.chars):
                return self.run(V.delete(self.text_, self.segs, (k, i), (k, i + 1)))
            if not s.editable:
                return self._pick(k)
            if k + 1 < len(self.segs):
                if self.segs[k + 1].editable:
                    return self.run(V.join(self.text_, self.segs, k + 1))
                return self._pick(k + 1)
            return None
        if e.key() == K.Key_Tab:
            return self.focusNextChild() if False else None
        if not t or not t.isprintable() or e.modifiers() & Qt.KeyboardModifier.ControlModifier and not e.modifiers() & Qt.KeyboardModifier.AltModifier:
            return super().keyPressEvent(e)
        raw = self.segs[self.place()[0]].kind == "raw"
        if t == "$" and not raw:
            return self.math_wanted.emit(False)
        if t == "\\" and not raw:
            r = self.cursorRect()
            self.line.setText("\\")
            self.line.move(self.viewport().mapToGlobal(r.bottomLeft() + QPoint(0, 4)))
            self.line.show()
            self.line.setFocus()
            return None
        return self.type(t)

    def _pick(self, k: int) -> None:
        """Select an object first; the next key deletes it."""
        c = self.textCursor()
        b = self.document().findBlockByNumber(k)
        c.setPosition(b.position())
        c.setPosition(b.position() + b.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def _delete(self) -> None:
        self._sync()
        a, b = self.ends()
        if a != b:
            self.run(V.delete(self.text_, self.segs, a, b))

    def inputMethodEvent(self, e) -> None:
        if e.commitString():
            self.type(e.commitString())
        else:
            super().inputMethodEvent(e)

    def createMimeDataFromSelection(self) -> QMimeData:
        self._sync()
        a, b = self.ends()
        m = QMimeData()
        x, y = V.selection(self.segs, a, b)
        s = self.text_[x:y]
        c = self.textCursor()
        m.setText(c.selectedText().replace("\u2029", "\n\n").replace(V.BR, "\n").replace(V.OBJ, "") if V.OBJ not in c.selectedText() else s)
        if V._balanced(s):
            m.setData(MIME, s.encode())
        return m

    def canInsertFromMimeData(self, m) -> bool:
        return m.hasText() or m.hasFormat(MIME) or m.hasImage() or m.hasUrls()

    def insertFromMimeData(self, m) -> None:
        host = self.window()
        if m.hasFormat(MIME):
            return self.type(bytes(m.data(MIME)).decode(), True)
        if m.hasImage() and not m.hasText() and hasattr(host, "paste_image"):
            return host.paste_image(m.imageData())
        s = m.text().replace("\r\n", "\n")
        raw = self.segs[self.place()[0]].kind == "raw"
        if not raw:
            s = re.sub(r"[ \t]*\n[ \t]*\n\s*", "\u2029", s.strip("\n"))
            s = re.sub(r"\s*\n\s*", " ", s)
        return self.type(s) if s else None

    # -- mouse --
    def mouseDoubleClickEvent(self, e) -> None:
        self._sync()
        k, i = self.place(self.cursorForPosition(e.position().toPoint()).position())
        s = self.segs[k]
        if not s.editable:
            return self.edit.emit(s.kind if s.kind != "chip" else "chip:" + s.info.get("kind", ""), s.start, s.end)
        r = self.cursorRect(self.cursorForPosition(e.position().toPoint()))
        j = i if e.position().x() >= r.x() else i - 1
        if 0 <= j < len(s.chars) and (a := s.chars[j].atom):
            return self.edit.emit(a.kind, a.start, a.end)
        return super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        if e.buttons() or not self.segs:
            return
        q = e.position().toPoint()
        k, i = self.place(self.cursorForPosition(q).position())
        s = self.segs[k]
        j = i if q.x() >= self.cursorRect(self.cursorForPosition(q)).x() else i - 1
        a = s.chars[j].atom if s.editable and 0 <= j < len(s.chars) else None
        import html

        if a and a.kind != "math":
            QToolTip.showText(e.globalPosition().toPoint(), "<p style='white-space:pre-wrap'>" + html.escape({"note": a.text, "comment": a.text, "label": f"Label {a.text}"}.get(a.kind, self.text_[a.start : a.end])[:500]) + "</p>", self)

    def contextMenuEvent(self, e) -> None:
        m = self.createStandardContextMenu()
        host = self.window()
        if hasattr(host, "editor_menu"):
            host.editor_menu(m, self, e.pos())
        m.exec(e.globalPos())

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        host = self.window()
        if e.mimeData().hasUrls() and hasattr(host, "drop_files"):
            self.setTextCursor(self.cursorForPosition(e.position().toPoint()))
            e.acceptProposedAction()
            host.drop_files([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.settings.set("visual.font_size", max(8, min(28, self.settings.get("visual.font_size", 12.5) + (0.5 if e.angleDelta().y() > 0 else -0.5))))
            return self.restyle()
        return super().wheelEvent(e)

    # -- page look --
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        side = max(28, int((self.width() - self.px() * 46) / 2))
        if self.viewportMargins().left() != side:
            self.setViewportMargins(side, 18, max(18, side - 14), 0)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self.viewport())
        lay = self.document().documentLayout()
        off = QSizeF(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
        px = self.px()
        ft = QFont(mathview.families()[1])
        ft.setPixelSize(round(px))
        small = QFont("Segoe UI")
        small.setPixelSize(round(px * 0.72))
        vp = QRect(self.viewport().rect())
        b = self.document().begin()
        k = 0
        prev = ""
        while b.isValid() and k < len(self.segs):
            r = lay.blockBoundingRect(b).translated(off.width(), off.height())
            s = self.segs[k]
            role = s.role
            if r.bottom() >= vp.top() - 40 and r.top() <= vp.bottom():
                L = b.layout()
                y = r.top() + (L.lineAt(0).y() if L.lineCount() else 0)
                h = L.lineAt(0).height() if L.lineCount() else px
                base = r.top() + (L.lineAt(0).y() + L.lineAt(0).ascent() if L.lineCount() else px)
                if s.kind == "item" and s.mark:
                    p.setFont(ft)
                    p.setPen(theme.color("text"))
                    x = px * 1.6 * max(1, s.level)
                    w = px * 1.5 if s.mark[:1] in "•◦▪·(" or s.mark[:1].isdigit() else px * 5
                    p.drawText(QRectF(x - w - px * 0.35, base - px * 1.2, w, px * 1.6), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, s.mark)
                elif s.kind == "caption":
                    p.setFont(small)
                    p.setPen(theme.color("accent"))
                    p.drawText(QRectF(0, base - px * 1.1, px * 5.7, px * 1.5), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, s.mark)
                elif s.kind == "math" and s.info.get("number"):
                    p.setFont(ft)
                    p.setPen(theme.color("text"))
                    p.drawText(QRectF(r.right() - px * 4 if r.right() < vp.right() else vp.right() - px * 4, y, px * 4, h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"({s.info['number']})")
                if role and role != prev and s.kind != "chip" and role not in ("center", "right", "quote"):
                    p.setFont(small)
                    p.setPen(theme.color("accent"))
                    name = role[8:].title() if role.startswith("theorem:") else role.title()
                    p.drawText(QRectF(1, r.top() - px * 0.95, px * 12, px), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
                for a, z, kind in self.marks:
                    if s.start < z and a < s.end:
                        p.fillRect(QRectF(0 if s.kind != "item" else 0, r.top(), 2.5, r.height()), theme.color("accent2" if kind == "comment" else "ok"))
            prev = role
            b = b.next()
            k += 1
        p.end()

    def zoom(self, d: float) -> None:
        self.settings.set("visual.font_size", max(8, min(28, self.settings.get("visual.font_size", 12.5) + d)))
        self.restyle()


__all__ = ["QApplication", "QPixmap", "VisualEdit"]
