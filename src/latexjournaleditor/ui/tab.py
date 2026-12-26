"""An open file: the shared text and the views on it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QTextDocument
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from ..core.fsutil import TextFormat, read_text_format, write_text
from ..latex.edits import Edit
from ..latex.format import Change
from ..project.model import Project
from .editor import CodeEditor, FindBar, Highlighter, apply_edits, doc_text, new_document, set_text
from .visual import VisualEdit


class Buffer(QObject):
    """The text of one file. All views share its document, so there is one undo history."""

    changed = Signal()

    def __init__(self, path: Path, project: Project | None):
        super().__init__()
        self.path, self.project = path, project
        t, self.fmt = read_text_format(path)
        self.doc: QTextDocument = new_document(t)
        self.hl = Highlighter(self.doc, {".bib": "bib", ".tex": "tex", ".sty": "tex", ".cls": "tex", ".ltx": "tex", ".tikz": "tex", ".bbl": "tex"}.get(path.suffix.lower(), "plain"))
        self.disk = t
        self.doc.contentsChange.connect(self._changed)
        self.doc.contentsChanged.connect(self._settled)
        self._changed(0, 0, 0)

    def _changed(self, _p: int, gone: int, came: int) -> None:
        # Highlighting reports a change without different text
        if self.project is not None:
            self.project.overlay[self.path] = doc_text(self.doc)
        if gone or came:
            self.changed.emit()

    def _settled(self) -> None:
        """contentsChange can come in the middle of a grouped undo, when the text is not final yet."""
        if self.project is not None:
            self.project.overlay[self.path] = doc_text(self.doc)

    @property
    def text(self) -> str:
        return doc_text(self.doc)

    @property
    def dirty(self) -> bool:
        return self.doc.isModified()

    def save(self) -> None:
        t = self.text
        if any(ord(c) > 255 for c in t) and self.fmt.encoding != "utf-8":
            self.fmt = TextFormat("utf-8", self.fmt.bom, self.fmt.newline)
        write_text(self.path, t, self.fmt)
        self.disk = t
        self.doc.setModified(False)

    def reload(self) -> None:
        t, self.fmt = read_text_format(self.path)
        set_text(self.doc, t)
        self.disk = t
        self.doc.setModified(False)

    def close(self) -> None:
        if self.project is not None:
            self.project.overlay.pop(self.path, None)


class _Keys(QObject):
    """Undo and redo belong to the window, whichever view has the focus."""

    def eventFilter(self, o, e) -> bool:
        if e.type() == QEvent.Type.ShortcutOverride and (e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo)):
            e.ignore()
            return True
        return False


MODES = ("source", "visual", "hybrid")


class Tab(QWidget):
    moved = Signal()
    mode_changed = Signal(str)
    edit_object = Signal(str, int, int)
    refused = Signal(str)

    def __init__(self, buf: Buffer, settings, find=None):
        super().__init__()
        self.buf, self.s = buf, settings
        self.path = buf.path
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.bar = FindBar(lambda: self.code)
        v.addWidget(self.bar)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        v.addWidget(self.split, 1)
        self.keys = _Keys(self)
        self.code = CodeEditor(buf.doc, settings, buf.path, buf.project)
        self.code.find = find
        self.code2: CodeEditor | None = None
        self.vis: VisualEdit | None = None
        self.split.addWidget(self.code)
        self.last: QWidget = self.code
        self.mode = "source"
        self._sync = False
        self._wire(self.code)
        self._t = QTimer(self, singleShot=True, interval=60)
        self._t.timeout.connect(self._follow)

    @property
    def is_tex(self) -> bool:
        return self.path.suffix.lower() in (".tex", ".ltx")

    def _wire(self, e: QWidget) -> None:
        e.installEventFilter(self.keys)
        e.installEventFilter(self)
        e.cursorPositionChanged.connect(lambda: self._moved(e))

    def eventFilter(self, o, e) -> bool:
        if e.type() == QEvent.Type.FocusIn and o in (self.code, self.code2, self.vis):
            self.last = o
        return False

    def _moved(self, e: QWidget) -> None:
        if not self._sync:
            if e.hasFocus() or self.mode != "hybrid":
                self.last = e
            self._t.start()

    def _follow(self) -> None:
        """In hybrid mode the other view shows the same place."""
        self.moved.emit()
        if self.mode != "hybrid" or not self.vis or self._sync:
            return
        self._sync = True
        try:
            if self.last is self.vis:
                a, b = self.vis.source_selection()
                c = self.code.textCursor()
                if (c.selectionStart(), c.selectionEnd()) != (a, b):
                    self.code.goto(a, b, False)
            else:
                c = self.code.textCursor()
                if self.vis.timer.isActive():
                    self.vis.timer.stop()
                    self.vis.refresh()
                self.vis.show_at(c.selectionStart(), c.selectionEnd() if c.hasSelection() else None)
        finally:
            self._sync = False

    # -- modes --
    def set_mode(self, m: str) -> None:
        if m == self.mode or m not in MODES or m != "source" and not self.is_tex:
            return
        a, b = self.selection()
        if m != "source" and not self.vis:
            self.vis = VisualEdit(self.buf.doc, self.s, self.path, self.buf.project)
            self.split.insertWidget(0, self.vis)
            self._wire(self.vis)
            self.vis.edit.connect(self.edit_object)
            self.vis.refused.connect(self.refused)
        self.mode = m
        self._sync = True
        self.code.setVisible(m != "visual")
        if self.code2:
            self.code2.setVisible(m == "source")
        if self.vis:
            self.vis.setVisible(m != "source")
            self.vis.set_live(m != "source")
            if m != "source":
                self.vis.show_at(a, b if b > a else None)
        if m != "visual":
            self.code.goto(a, b, False)
        self._sync = False
        if m == "hybrid":
            w = self.split.width() // 2
            self.split.setSizes([w] * self.split.count())
        self.last = self.vis if m != "source" else self.code
        self.last.setFocus()
        self.mode_changed.emit(m)
        self.moved.emit()

    def set_split(self, on: bool) -> None:
        if on and not self.code2:
            self.set_mode("source")
            self.code2 = CodeEditor(self.buf.doc, self.s, self.path, self.buf.project)
            self.code2.find = self.code.find
            self._wire(self.code2)
            for sig in ("open_link", "jump_to_pdf", "comment_clicked"):
                getattr(self.code2, sig).connect(getattr(self.code, sig))
            self.split.addWidget(self.code2)
            self.split.setSizes([self.split.width() // 2] * self.split.count())
            self.code2.goto(self.code.textCursor().position(), None, False)
        elif not on and self.code2:
            if self.last is self.code2:
                self.last = self.code
            self.code2.setParent(None)
            self.code2.deleteLater()
            self.code2 = None

    # -- one selection model for all views --
    @property
    def active(self) -> QWidget:
        if self.mode == "visual":
            return self.vis
        if self.mode == "source" and self.last is self.vis:
            return self.code
        return self.last

    def selection(self) -> tuple[int, int]:
        e = self.active
        if e is self.vis:
            e._sync()
            return e.source_selection()
        c = e.textCursor()
        return c.selectionStart(), c.selectionEnd()

    def text(self) -> str:
        return self.buf.text

    def goto(self, a: int, b: int | None = None, focus: bool = True) -> None:
        if self.mode != "visual":
            (self.active if self.active is not self.vis else self.code).goto(a, b, focus and self.active is not self.vis)
        if self.vis and self.mode != "source":
            self.vis._sync()
            self.vis.show_at(a, b)
            if focus and self.active is self.vis:
                self.vis.setFocus()

    def apply(self, edits: list[Edit], select: tuple[int, int] | None = None, pin: bool = False) -> None:
        e = self.active
        self._sync = True
        try:
            if self.vis:
                self.vis.busy = True
            apply_edits(self.buf.doc, edits)
        finally:
            if self.vis:
                self.vis.busy = False
        if self.vis and self.mode != "source":
            self.vis.after_change(select, pin and e is self.vis)
        if select and self.mode != "visual":
            (e if e is not self.vis else self.code).goto(*select, False)
        self._sync = False
        e.setFocus()
        self.moved.emit()

    def change(self, c: Change) -> None:
        sel = c.select
        self.apply(c.edits, sel, bool(sel and sel[0] == sel[1]))

    def views(self) -> list[CodeEditor]:
        return [x for x in (self.code, self.code2) if x]
