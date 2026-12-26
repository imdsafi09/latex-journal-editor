"""Side-by-side views: two texts, two PDFs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..latex.edits import line_diff
from . import theme
from .dialogs import tool
from .editor import CodeEditor, Highlighter, new_document
from .pdfview import PdfPanel


class TextCompare(QWidget):
    """Two texts with the changed lines marked. Scrolling follows the matching lines."""

    def __init__(self, settings, left: str = "Before", right: str = "After"):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        h = QHBoxLayout()
        v.addLayout(h)
        self.info = QLabel()
        h.addWidget(self.info)
        h.addStretch(1)
        h.addWidget(tool("Previous change", "mdi6.arrow-up", lambda: self.go(-1)))
        h.addWidget(tool("Next change", "mdi6.arrow-down", lambda: self.go(1)))
        sp = QSplitter()
        v.addWidget(sp, 1)
        self.ed: list[CodeEditor] = []
        self.head = []
        for t in (left, right):
            w = QWidget()
            q = QVBoxLayout(w)
            q.setContentsMargins(0, 0, 0, 0)
            x = QLabel(t)
            x.setObjectName("h2")
            q.addWidget(x)
            e = CodeEditor(new_document(""), settings)
            e.setReadOnly(True)
            e.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            q.addWidget(e, 1)
            sp.addWidget(w)
            self.ed.append(e)
            self.head.append(x)
        self.blocks: list[tuple[str, int, int, int, int]] = []
        self.at = -1
        self.busy = False
        for i, e in enumerate(self.ed):
            e.verticalScrollBar().valueChanged.connect(lambda _, i=i: self._follow(i))
        self.keep = []

    def show_texts(self, a: str, b: str, titles: tuple[str, str] | None = None) -> None:
        self.keep = []
        for e, t in zip(self.ed, (a, b), strict=True):
            d = new_document(t)
            d.setParent(e)
            self.keep.append(Highlighter(d))
            e.setDocument(d)
            e.apply_settings()
            e.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        if titles:
            for x, t in zip(self.head, titles, strict=True):
                x.setText(t)
        self.blocks = line_diff(a, b)
        ch = [x for x in self.blocks if x[0] != "equal"]
        self.info.setText(f"{len(ch)} changed place{'s' * (len(ch) != 1)}" if ch else "No differences")
        for k, e in enumerate(self.ed):
            out = []
            for x in ch:
                lo, hi = x[1 + 2 * k], x[2 + 2 * k]
                for n in range(lo, hi):
                    s = QTextEdit.ExtraSelection()
                    s.cursor = QTextCursor(e.document().findBlockByNumber(n))
                    s.format.setBackground(theme.color("del" if k == 0 else "add"))
                    s.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                    out.append(s)
            e._extras = lambda e=e, out=out: e.setExtraSelections(out)
            e.setExtraSelections(out)
        self.at = -1

    def go(self, d: int) -> None:
        ch = [x for x in self.blocks if x[0] != "equal"]
        if not ch:
            return
        self.at = (self.at + d) % len(ch) if self.at >= 0 or d > 0 else len(ch) - 1
        x = ch[self.at]
        self.busy = True
        self.ed[0].goto_line(x[1] + 1)
        self.ed[1].goto_line(x[3] + 1)
        self.busy = False
        self.info.setText(f"Change {self.at + 1} of {len(ch)}")

    def _map(self, line: int, side: int) -> int:
        for _, a0, a1, b0, b1 in self.blocks:
            lo, hi, to, te = (a0, a1, b0, b1) if side == 0 else (b0, b1, a0, a1)
            if lo <= line < hi:
                return min(to + line - lo, max(to, te - 1))
        return line

    def _follow(self, i: int) -> None:
        if self.busy:
            return
        self.busy = True
        n = self.ed[i].firstVisibleBlock().blockNumber()
        self.ed[1 - i].verticalScrollBar().setValue(self._map(n, i))
        self.busy = False


class PdfCompare(QWidget):
    def __init__(self, left: str = "Original", right: str = "Converted"):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.sync = QCheckBox("Scroll both together")
        self.sync.setChecked(True)
        v.addWidget(self.sync)
        sp = QSplitter()
        v.addWidget(sp, 1)
        self.p: list[PdfPanel] = []
        self.busy = False
        for i, t in enumerate((left, right)):
            w = QWidget()
            q = QVBoxLayout(w)
            q.setContentsMargins(0, 0, 0, 0)
            x = QLabel(t)
            x.setObjectName("h2")
            q.addWidget(x)
            pp = PdfPanel()
            pp.view.message = "No PDF"
            q.addWidget(pp, 1)
            sp.addWidget(w)
            self.p.append(pp)
            pp.view.verticalScrollBar().valueChanged.connect(lambda _, i=i: self._follow(i))

    def load(self, a: Path | None, b: Path | None) -> None:
        self.p[0].view.load(a)
        self.p[1].view.load(b)

    def _follow(self, i: int) -> None:
        if self.busy or not self.sync.isChecked():
            return
        a, b = self.p[i].view.verticalScrollBar(), self.p[1 - i].view.verticalScrollBar()
        self.busy = True
        b.setValue(round(a.value() / max(1, a.maximum()) * b.maximum()))
        self.busy = False


__all__ = ["PdfCompare", "Qt", "TextCompare"]
