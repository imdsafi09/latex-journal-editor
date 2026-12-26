"""The source editor."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QKeySequence,
    QPainter,
    QSyntaxHighlighter,
    QTextBlock,
    QTextBlockUserData,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.diagnostics import Diagnostic, Severity
from ..latex import specs
from ..latex.complete import Item, complete
from ..latex.edits import Edit, minimal, ordered
from . import theme

_ = QCompleter


class Fold(QTextBlockUserData):
    pass


class Highlighter(QSyntaxHighlighter):
    """Line based, so that typing in a long file stays fast. The state carries math and verbatim over lines."""

    TEXT, MATH, DOLLAR2, BRACKET, VERB = 0, 1, 2, 3, 100
    _tok = re.compile(r"""(?P<esc>\\[%&\#$_{}])|(?P<comment>%.*)|(?P<verb>\\verb\*?(?P<vd>[^\sA-Za-z*]).*?(?P=vd))|(?P<env>\\(?:begin|end)\s*\{[^{}]*\})|(?P<open>\\\[)|(?P<close>\\\])|(?P<iopen>\\\()|(?P<iclose>\\\))
        |(?P<key>\\(?:cite[a-zA-Z]*|[a-zA-Z]*cite[a-z]*|ref|eqref|autoref|[cC]ref|pageref|label|bibliography|bibliographystyle|includegraphics|input|include|usepackage|documentclass|url)\*?)(?P<ka>(?:\s*\[[^\]]*\])*\s*\{[^{}]*\}?)?
        |(?P<sec>\\(?:part|chapter|(?:sub){0,2}section|(?:sub)?paragraph)\*?(?![a-zA-Z]))|(?P<cmd>\\(?:[a-zA-Z@]+\*?|.))|(?P<d2>\$\$)|(?P<d1>\$)|(?P<brace>[{}\[\]&])""", re.X)
    _verbs = sorted(specs.VERBATIM)

    def __init__(self, doc: QTextDocument, kind: str = "tex"):
        super().__init__(doc)
        self.kind = kind
        self.reload()

    def reload(self) -> None:
        def f(k: str, bold=False, italic=False) -> QTextCharFormat:
            q = QTextCharFormat()
            q.setForeground(theme.color(k))
            if bold:
                q.setFontWeight(600)
            q.setFontItalic(italic)
            return q

        self.f = {"cmd": f("cmd"), "env": f("env", True), "math": f("math"), "comment": f("comment", italic=True), "key": f("cmd"), "ka": f("key"), "brace": f("brace"), "sec": f("env", True), "verb": f("string"), "string": f("string")}
        self.rehighlight()

    def highlightBlock(self, s: str) -> None:
        if self.kind == "bib":
            return self._bib(s)
        if self.kind == "plain":
            return None
        st = max(self.previousBlockState(), 0)
        i = 0
        if st >= self.VERB:
            name = self._verbs[st - self.VERB]
            j = s.find(f"\\end{{{name}}}")
            if j < 0:
                self.setFormat(0, len(s), self.f["verb"])
                return self.setCurrentBlockState(st)
            self.setFormat(0, j, self.f["verb"])
            i, st = j, self.TEXT
        start = i
        math = st in (self.MATH, self.DOLLAR2, self.BRACKET)
        inline = -1
        for m in self._tok.finditer(s, i):
            k, a = m.lastgroup, m.start()
            k = next(n for n in ("esc", "comment", "verb", "env", "open", "close", "iopen", "iclose", "key", "sec", "cmd", "d2", "d1", "brace") if m[n] is not None)
            if math or inline >= 0:
                self.setFormat(start, a - start, self.f["math"])
            start = m.end()
            if k == "comment":
                self.setFormat(a, len(s) - a, self.f["comment"])
                break
            if k == "env":
                name = m[0][m[0].index("{") + 1 : -1].strip()
                self.setFormat(a, m.end() - a, self.f["env"])
                begin = m[0].startswith("\\begin")
                if begin and name in self._verbs:
                    self.setFormat(m.end(), len(s) - m.end(), self.f["verb"])
                    return self.setCurrentBlockState(self.VERB + self._verbs.index(name))
                if name in specs.MATH_ENVS:
                    math, st = begin, self.MATH if begin else self.TEXT
            elif k in ("open", "close"):
                math, st = k == "open", self.BRACKET if k == "open" else self.TEXT
                self.setFormat(a, 2, self.f["env"])
            elif k == "d2":
                math = not math
                st = self.DOLLAR2 if math else self.TEXT
                self.setFormat(a, 2, self.f["env"])
            elif k in ("d1", "iopen", "iclose"):
                self.setFormat(a, m.end() - a, self.f["math"])
                inline = -1 if inline >= 0 or k == "iclose" else a
            elif k == "key":
                self.setFormat(a, len(m["key"]), self.f["key"])
                if m["ka"]:
                    self.setFormat(m.start("ka"), len(m["ka"]), self.f["ka"])
            elif k == "esc":
                if math or inline >= 0:
                    self.setFormat(a, 2, self.f["math"])
            else:
                self.setFormat(a, m.end() - a, self.f[k])
        else:
            if math or inline >= 0:
                self.setFormat(start, len(s) - start, self.f["math"])
        self.setCurrentBlockState(st)
        return None

    def _bib(self, s: str) -> None:
        if m := re.match(r"\s*(@\w+)\s*[{(]\s*([^,\s]*)", s):
            self.setFormat(m.start(1), len(m[1]), self.f["env"])
            self.setFormat(m.start(2), len(m[2]), self.f["ka"])
        elif m := re.match(r"\s*([\w-]+)\s*=", s):
            self.setFormat(m.start(1), len(m[1]), self.f["cmd"])
            self.setFormat(m.end(), len(s) - m.end(), self.f["string"])


class Gutter(QWidget):
    def __init__(self, ed: CodeEditor):
        super().__init__(ed)
        self.ed = ed
        self.setMouseTracking(True)

    def sizeHint(self) -> QSize:
        return QSize(self.ed.gutter_width(), 0)

    def paintEvent(self, e) -> None:
        self.ed.paint_gutter(e)

    def mousePressEvent(self, e) -> None:
        self.ed.gutter_click(e.position().toPoint())


class Popup(QListWidget):
    """Completion list. The editor keeps the focus."""

    def __init__(self, ed: CodeEditor):
        super().__init__(ed)
        self.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.itemClicked.connect(lambda _: ed.accept_completion())

    def fill(self, items: list[Item]) -> None:
        self.clear()
        for it in items:
            w = QListWidgetItem(f"{it.label}   {it.detail}" if it.detail else it.label)
            w.setData(Qt.ItemDataRole.UserRole, it)
            self.addItem(w)
        self.setCurrentRow(0)
        fm = self.fontMetrics()
        self.resize(min(560, max(240, max(fm.horizontalAdvance(self.item(i).text()) for i in range(min(40, self.count()))) + 40)), min(10, self.count()) * (self.sizeHintForRow(0) or 20) + 6)


def new_document(text: str) -> QTextDocument:
    d = QTextDocument()
    d.setDocumentLayout(QPlainTextDocumentLayout(d))
    d.setPlainText(text)
    d.setModified(False)
    return d


def doc_text(d: QTextDocument) -> str:
    return d.toPlainText()


def apply_edits(doc: QTextDocument, edits: list[Edit]) -> None:
    """All edits as one step of the undo history."""
    if not edits:
        return
    c = QTextCursor(doc)
    c.beginEditBlock()
    try:
        # Same-place insertions keep their order because we go backwards
        for e in reversed(ordered(edits)):
            c.setPosition(e.start)
            c.setPosition(e.end, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(e.text)
    finally:
        c.endEditBlock()


def set_text(doc: QTextDocument, text: str) -> None:
    if e := minimal(doc_text(doc), text):
        apply_edits(doc, [e])


class CodeEditor(QPlainTextEdit):
    jump_to_pdf = Signal()
    open_link = Signal(int)  # position that was control-clicked
    comment_clicked = Signal(int)

    def __init__(self, doc: QTextDocument, settings, path: Path | None = None, project=None):
        super().__init__()
        self.setObjectName("code")
        self.settings, self.path, self.project = settings, path, project
        self.setDocument(doc)
        self.setAccessibleName(f"Source of {path.name}" if path else "Source")
        self.gutter = Gutter(self)
        self.diags: list[Diagnostic] = []
        self.marks: list[tuple[int, int, str]] = []  # (start, end, kind): comments and tracked changes
        self.find_hits: list[tuple[int, int]] = []
        self.bookmarks: set[int] = set()
        self.popup = Popup(self)
        self.popup.hide()
        self._typed = 0
        self.find = None  # distribution lookup
        self.extra_cursor_hint = ""
        self.blockCountChanged.connect(lambda _: self._margins())
        self.updateRequest.connect(self._scrolled)
        self.cursorPositionChanged.connect(self._extras)
        self.apply_settings()

    # -- look --
    def apply_settings(self) -> None:
        f = theme.mono(self.settings.get("editor.font_size"), self.settings.get("editor.font"))
        self.setFont(f)
        self.document().setDefaultFont(f)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * self.settings.get("editor.tab_width"))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if self.settings.get("editor.wrap") else QPlainTextEdit.LineWrapMode.NoWrap)
        self.setCursorWidth(2)
        self._margins()
        self._extras()

    def gutter_width(self) -> int:
        return 26 + self.fontMetrics().horizontalAdvance("9") * max(3, len(str(self.blockCount())))

    def _margins(self) -> None:
        self.setViewportMargins(self.gutter_width() + 6, 0, 0, 0)

    def _scrolled(self, r: QRect, dy: int) -> None:
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, r.y(), self.gutter.width(), r.height())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        c = self.contentsRect()
        self.gutter.setGeometry(c.left(), c.top(), self.gutter_width(), c.height())

    def paint_gutter(self, e) -> None:
        p = QPainter(self.gutter)
        p.fillRect(e.rect(), theme.color("panel"))
        worst: dict[int, Severity] = {}
        for d in self.diags:
            if d.line and (d.line not in worst or d.severity.rank < worst[d.line].rank):
                worst[d.line] = d.severity
        marked = {self.document().findBlock(a).blockNumber() + 1: k for a, _, k in self.marks}
        cur = self.textCursor().blockNumber()
        b = self.firstVisibleBlock()
        y = self.blockBoundingGeometry(b).translated(self.contentOffset()).top()
        h = self.fontMetrics().height()
        p.setFont(self.font())
        while b.isValid() and y <= e.rect().bottom():
            if b.isVisible():
                n = b.blockNumber() + 1
                p.setPen(theme.color("text" if n - 1 == cur else "gutter"))
                p.drawText(0, round(y), self.gutter.width() - 10, h, Qt.AlignmentFlag.AlignRight, str(n))
                if n in worst:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(theme.color(worst[n].value))
                    p.drawEllipse(5, round(y + h / 2 - 3.5), 7, 7)
                if n in marked:
                    p.fillRect(self.gutter.width() - 4, round(y), 3, h, theme.color("accent2" if marked[n] == "comment" else "ok"))
                if n in self.bookmarks:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(theme.color("accent"))
                    p.drawRect(4, round(y + 3), 4, h - 6)
            y += self.blockBoundingRect(b).height()
            b = b.next()
        p.end()

    def gutter_click(self, q: QPoint) -> None:
        c = self.cursorForPosition(QPoint(0, q.y()))
        n = c.blockNumber() + 1
        hit = next((a for a, _, k in self.marks if k == "comment" and self.document().findBlock(a).blockNumber() + 1 == n), None)
        if hit is not None:
            self.comment_clicked.emit(hit)
        c.select(QTextCursor.SelectionType.LineUnderCursor)
        self.setTextCursor(c)

    # -- marks --
    def _extras(self) -> None:
        out = []

        def add(a: int, b: int, bg: QColor | None = None, line: QColor | None = None, full: bool = False) -> None:
            s = QTextEdit.ExtraSelection()
            c = QTextCursor(self.document())
            n = self.document().characterCount() - 1
            c.setPosition(min(a, n))
            c.setPosition(min(b, n), QTextCursor.MoveMode.KeepAnchor)
            s.cursor = c
            if bg:
                s.format.setBackground(bg)
            if full:
                s.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            if line:
                s.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
                s.format.setUnderlineColor(line)
            out.append(s)

        c = self.textCursor()
        if self.settings.get("editor.current_line") and not c.hasSelection():
            add(c.position(), c.position(), theme.color("current"), full=True)
        for a, b, k in self.marks:
            add(a, b, theme.color("accent2", 45) if k == "comment" else theme.color("add"))
        for a, b in self.find_hits[:2000]:
            add(a, b, theme.color("warning", 70))
        for d in self.diags:
            if d.line and d.line <= self.blockCount():
                bl = self.document().findBlockByNumber(d.line - 1)
                t = bl.text()
                i = d.data.get("pos", -1) - bl.position()
                if not 0 <= i < len(t):
                    i = len(t) - len(t.lstrip())
                j = len(t)
                if m := re.compile(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])*(?:\{[^{}]*\})?|\S+").match(t, i):
                    j = m.end()
                add(bl.position() + i, bl.position() + max(j, i + 1), line=theme.color(d.severity.value))
        if m := self._match():
            for a in m:
                add(a, a + 1, theme.color("select"))
        self.setExtraSelections(out)

    def _match(self) -> tuple[int, int] | None:
        """The brace at the cursor and its partner."""
        t, p = self.document(), self.textCursor().position()
        for q in (p, p - 1):
            ch = t.characterAt(q) if q >= 0 else ""
            if ch in ("{", "}", "[", "]") and t.characterAt(q - 1) != "\\":
                o, c, step = (ch, {"{": "}", "[": "]"}[ch], 1) if ch in "{[" else (ch, {"}": "{", "]": "["}[ch], -1)
                d, i, n = 0, q, 0
                end = t.characterCount()
                while 0 <= i < end and n < 20000:
                    x = t.characterAt(i)
                    if x in (o, c) and t.characterAt(i - 1) != "\\":
                        d += 1 if x == o else -1
                        if d == 0:
                            return q, i
                    i += step
                    n += 1
        return None

    def set_diagnostics(self, ds: list[Diagnostic]) -> None:
        self.diags = ds
        self._extras()
        self.gutter.update()

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            q = self.viewport().mapFrom(self, e.pos())
            line = self.cursorForPosition(q).blockNumber() + 1
            hits = [d for d in self.diags if d.line == line]
            import html

            from PySide6.QtWidgets import QToolTip

            if hits:
                QToolTip.showText(e.globalPos(), "<br>".join(f"<b>{html.escape(d.message)}</b>" + (f"<br>{html.escape(d.hint)}" if d.hint else "") for d in hits), self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    # -- positions --
    def goto(self, pos: int, end: int | None = None, focus: bool = True) -> None:
        c = self.textCursor()
        n = self.document().characterCount() - 1
        c.setPosition(max(0, min(pos, n)))
        if end is not None:
            c.setPosition(max(0, min(end, n)), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)
        self.centerCursor()
        if focus:
            self.setFocus()

    def goto_line(self, n: int) -> None:
        self.goto(self.document().findBlockByNumber(max(0, n - 1)).position())

    def line(self) -> int:
        return self.textCursor().blockNumber() + 1

    # -- typing --
    _PAIR = {"{": "}", "[": "]", "(": ")", "$": "$"}

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        if self.popup.isVisible():
            if e.key() in (K.Key_Down, K.Key_Up, K.Key_PageDown, K.Key_PageUp):
                n = self.popup.count()
                d = {K.Key_Down: 1, K.Key_Up: -1, K.Key_PageDown: 9, K.Key_PageUp: -9}[e.key()]
                self.popup.setCurrentRow((self.popup.currentRow() + d) % n if abs(d) == 1 else max(0, min(n - 1, self.popup.currentRow() + d)))
                return
            if e.key() in (K.Key_Return, K.Key_Enter, K.Key_Tab):
                return self.accept_completion()
            if e.key() == K.Key_Escape:
                return self.popup.hide()
        c, t = self.textCursor(), e.text()
        if e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo):
            return e.ignore()  # the window undoes, so that both views agree
        if e.key() == K.Key_Space and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return self.suggest(True)
        if e.key() == K.Key_Tab and not e.modifiers():
            if c.hasSelection() and "\u2029" in c.selectedText():
                return self.indent(1)
            nxt = self.document().characterAt(c.position())
            if not c.hasSelection() and nxt and nxt in "}])$" and self.document().characterAt(c.position() - 1) not in ("\u2029", " ", ""):
                c.movePosition(QTextCursor.MoveOperation.Right)  # leave the argument; go on to the next one
                if self.document().characterAt(c.position()) == "{":
                    c.movePosition(QTextCursor.MoveOperation.Right)
                return self.setTextCursor(c)
            return c.insertText(" " * self.settings.get("editor.tab_width"))
        if e.key() == K.Key_Backtab:
            return self.indent(-1)
        if e.key() in (K.Key_Return, K.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return self._newline(c)
        if self.settings.get("editor.autoclose") and t in self._PAIR and t:
            prev = self.document().characterAt(c.position() - 1)
            nxt = self.document().characterAt(c.position())
            if c.hasSelection():
                s = c.selectedText().replace("\u2029", "\n")
                a = c.selectionStart()
                c.insertText(t + s + self._PAIR[t])
                return self.goto_sel(a + 1, a + 1 + len(s))
            if t == "$" and nxt == "$":
                c.movePosition(QTextCursor.MoveOperation.Right)
                return self.setTextCursor(c)
            if prev != "\\" and (not nxt or nxt in " \u2029}])$,.;:~\n") and not (t == "$" and prev.isalnum()) and t != "(":
                c.insertText(t + self._PAIR[t])
                c.movePosition(QTextCursor.MoveOperation.Left)
                self.setTextCursor(c)
                return self._after_typing(t)
        if t and t in "}]" and self.document().characterAt(c.position()) == t and not c.hasSelection() and self.settings.get("editor.autoclose"):
            c.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(c)
            return self.popup.hide()
        if e.key() == K.Key_Backspace and not c.hasSelection() and not e.modifiers():
            a, b = self.document().characterAt(c.position() - 1), self.document().characterAt(c.position())
            if a in ("{", "[", "$") and a and b == self._PAIR[a] and self.settings.get("editor.autoclose"):
                c.movePosition(QTextCursor.MoveOperation.Left)
                c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, 2)
                c.removeSelectedText()
                return self.popup.hide()
        super().keyPressEvent(e)
        if t and t.isprintable() or e.key() == K.Key_Backspace:
            self._after_typing(t)
        elif self.popup.isVisible() and e.key() not in (K.Key_Shift, K.Key_Control, K.Key_Alt):
            self.popup.hide()
        return None

    def goto_sel(self, a: int, b: int) -> None:
        c = self.textCursor()
        c.setPosition(a)
        c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def _newline(self, c: QTextCursor) -> None:
        line = c.block().text()
        left = line[: c.positionInBlock()]
        ind = re.match(r"\s*", left)[0]
        c.beginEditBlock()
        m = re.search(r"\\begin\{([^{}]+)\}(?:\[[^\]]*\]|\{[^{}]*\})*\s*$", left)
        if m and not line[c.positionInBlock() :].strip():
            rest = "".join(self._block_texts(c.block().next(), 400))
            t = left + rest
            opened = t.count(f"\\begin{{{m[1]}}}") - t.count(f"\\end{{{m[1]}}}")
            inner = ind + ("" if m[1] == "document" else "  ")
            item = "\\item " if m[1] in ("itemize", "enumerate") else ""
            if opened > 0:
                c.insertText(f"\n{inner}{item}\n{ind}\\end{{{m[1]}}}")
                c.setPosition(c.position() - len(f"\n{ind}\\end{{{m[1]}}}"))
            else:
                c.insertText(f"\n{inner}")
        elif re.match(r"\s*\\item\s*$", left) and not line[c.positionInBlock() :].strip():
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)  # an empty item ends the list
            c.insertText("")
        elif re.match(r"\s*\\item\b", left) and left.strip() != "\\item":
            c.insertText(f"\n{ind}\\item ")
        else:
            c.insertText("\n" + ind)
        c.endEditBlock()
        self.setTextCursor(c)
        self.ensureCursorVisible()
        self.popup.hide()

    @staticmethod
    def _block_texts(b: QTextBlock, n: int):
        while b.isValid() and n:
            yield b.text() + "\n"
            b = b.next()
            n -= 1

    def indent(self, d: int) -> None:
        c = self.textCursor()
        a, b = self.document().findBlock(c.selectionStart()), self.document().findBlock(max(c.selectionStart(), c.selectionEnd() - (1 if c.hasSelection() else 0)))
        pad = " " * self.settings.get("editor.tab_width")
        c.beginEditBlock()
        while True:
            q = QTextCursor(a)
            if d > 0:
                q.insertText(pad)
            else:
                n = min(len(pad), len(a.text()) - len(a.text().lstrip(" ")))
                q.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, n)
                q.removeSelectedText()
            if a == b:
                break
            a = a.next()
        c.endEditBlock()

    def toggle_comment(self) -> None:
        c = self.textCursor()
        a = self.document().findBlock(c.selectionStart()).blockNumber()
        b = self.document().findBlock(max(c.selectionStart(), c.selectionEnd() - (1 if c.hasSelection() else 0))).blockNumber()
        bl = [self.document().findBlockByNumber(i) for i in range(a, b + 1)]
        on = not all(x.text().lstrip().startswith("%") for x in bl if x.text().strip())
        es = []
        for x in bl:
            t = x.text()
            if on and t.strip():
                es.append(Edit(x.position(), x.position(), "% "))
            elif not on and (m := re.match(r"(\s*)% ?", t)):
                es.append(Edit(x.position() + len(m[1]), x.position() + m.end(), ""))
        apply_edits(self.document(), es)

    def contextMenuEvent(self, e) -> None:
        m = self.createStandardContextMenu()
        host = self.window()
        if hasattr(host, "editor_menu"):
            host.editor_menu(m, self, e.pos())
        m.exec(e.globalPos())

    def mousePressEvent(self, e) -> None:
        self.popup.hide()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton and e.modifiers() & Qt.KeyboardModifier.ControlModifier and not self.textCursor().hasSelection():
            self.open_link.emit(self.cursorForPosition(e.position().toPoint()).position())

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            n = max(6, min(36, self.settings.get("editor.font_size") + (1 if e.angleDelta().y() > 0 else -1)))
            self.settings.set("editor.font_size", n)
            self.apply_settings()
            return
        super().wheelEvent(e)

    def focusOutEvent(self, e) -> None:
        self.popup.hide()
        super().focusOutEvent(e)

    # -- completion --
    def _after_typing(self, t: str) -> None:
        self.suggest(False)

    def _open_envs(self) -> list[str]:
        t = self.document().toPlainText()[: self.textCursor().position()]
        st: list[str] = []
        for m in re.finditer(r"\\(begin|end)\{([^{}]*)\}", t[-200000:]):
            if m[1] == "begin":
                st.append(m[2])
            elif m[2] in st:
                while st.pop() != m[2]:
                    pass
        return st

    def suggest(self, asked: bool) -> None:
        c = self.textCursor()
        before = c.block().text()[: c.positionInBlock()]
        if self.path and self.path.suffix.lower() == ".bib":
            return
        if re.search(r"(?<!\\)%", before):
            return self.popup.hide()
        from ..latex.complete import context

        what, typed = context(before)
        if not what or not asked and what == "command" and len(typed) < 3:
            return self.popup.hide()
        envs = self._open_envs() if what == "end" else []
        try:
            items, n = complete(self.project, self.path, before, envs, self.find)
        except (OSError, RecursionError):
            return self.popup.hide()
        if not items or len(items) == 1 and items[0].insert.split("{")[0].replace("|", "") == typed and not asked:
            return self.popup.hide()
        self._typed = n
        self.popup.fill(items)
        r = self.cursorRect()
        q = self.viewport().mapToGlobal(r.bottomLeft() + QPoint(-6, 3))
        scr = self.screen().availableGeometry()
        if q.y() + self.popup.height() > scr.bottom():
            q.setY(self.viewport().mapToGlobal(r.topLeft()).y() - self.popup.height() - 3)
        q.setX(min(q.x(), scr.right() - self.popup.width()))
        self.popup.move(q)
        self.popup.show()

    def accept_completion(self) -> None:
        w = self.popup.currentItem()
        self.popup.hide()
        if not w:
            return
        it: Item = w.data(Qt.ItemDataRole.UserRole)
        c = self.textCursor()
        line = c.block().text()
        ind = re.match(r"\s*", line)[0]
        s = it.insert.replace("\n", "\n" + ind)
        c.beginEditBlock()
        c.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, self._typed)
        after = line[c.positionInBlock() + self._typed :] if False else c.block().text()[max(c.position(), c.anchor()) - c.block().position() :]
        if it.kind == "environment" and after.startswith("}"):
            c.setPosition(c.selectionEnd() + 1)
            c.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, self._typed + 1)
        elif it.kind in ("command", "own command") and after.startswith("{") and "{" in s:
            s = s.split("{")[0]
        i = s.find("|")
        a = c.selectionStart()
        c.insertText(s.replace("|", "", 1))
        c.setPosition(a + (i if i >= 0 else len(s)))
        c.endEditBlock()
        self.setTextCursor(c)
        if i >= 0 and it.kind in ("command", "environment") and s[i - 1 : i] == "{":
            QTimer.singleShot(0, lambda: self.suggest(False))

    def insertFromMimeData(self, m) -> None:
        host = self.window()
        if m.hasImage() and not m.hasText() and hasattr(host, "paste_image"):
            return host.paste_image(m.imageData())
        super().insertFromMimeData(m)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        host = self.window()
        if e.mimeData().hasUrls() and hasattr(host, "drop_files"):
            self.setTextCursor(self.cursorForPosition(e.position().toPoint()))
            e.acceptProposedAction()
            return host.drop_files([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])
        super().dropEvent(e)


class FindBar(QFrame):
    """Search and replace in the current file."""

    def __init__(self, get_editor):
        super().__init__()
        self.setObjectName("notice")
        self.get = get_editor
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 6, 8, 6)
        v.setSpacing(4)
        a, b = QHBoxLayout(), QHBoxLayout()
        v.addLayout(a)
        self.brow = QWidget()
        self.brow.setLayout(b)
        b.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.brow)
        self.what, self.repl = QLineEdit(), QLineEdit()
        self.what.setPlaceholderText("Find")
        self.repl.setPlaceholderText("Replace with")
        self.what.setClearButtonEnabled(True)
        self.case, self.word, self.rx, self.sel = QCheckBox("Match case"), QCheckBox("Whole words"), QCheckBox("Regular expression"), QCheckBox("In selection")
        self.info = QLabel()
        self.info.setObjectName("dim")

        def btn(text: str, icon: str, fn) -> QToolButton:
            x = QToolButton()
            x.setText(text)
            x.setToolTip(text)
            x.setAccessibleName(text)
            if icon:
                x.setIcon(theme.icon(icon))
            x.clicked.connect(lambda: fn())
            return x

        a.addWidget(self.what, 1)
        a.addWidget(btn("Previous", "mdi6.arrow-up", lambda: self.go(-1)))
        a.addWidget(btn("Next", "mdi6.arrow-down", lambda: self.go(1)))
        for x in (self.case, self.word, self.rx, self.sel):
            a.addWidget(x)
            x.toggled.connect(self.search)
        a.addWidget(self.info)
        a.addWidget(btn("Close", "mdi6.close", self.close_bar))
        b.addWidget(self.repl, 1)
        for t, f in (("Replace", self.replace), ("Replace all", self.replace_all)):
            x = btn(t, "", f)
            x.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            b.addWidget(x)
        self._range: tuple[int, int] | None = None
        self.what.textChanged.connect(self.search)
        self.what.returnPressed.connect(lambda: self.go(1))
        self.repl.returnPressed.connect(self.replace)
        self.sel.toggled.connect(self._pick_range)
        self.hide()

    def open(self, replace: bool) -> None:
        ed = self.get()
        self.brow.setVisible(replace)
        self.show()
        if ed and (s := ed.textCursor().selectedText()) and "\u2029" not in s and len(s) < 200:
            self.what.setText(s if not self.rx.isChecked() else re.escape(s))
        self.what.setFocus()
        self.what.selectAll()
        self.search()

    def close_bar(self) -> None:
        self.hide()
        if ed := self.get():
            ed.find_hits = []
            ed._extras()
            ed.setFocus()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)

    def _pick_range(self, on: bool) -> None:
        ed = self.get()
        c = ed.textCursor() if ed else None
        self._range = (c.selectionStart(), c.selectionEnd()) if on and c and c.hasSelection() else None
        self.search()

    def pattern(self) -> re.Pattern | None:
        s = self.what.text()
        if not s:
            return None
        if not self.rx.isChecked():
            s = re.escape(s)
        if self.word.isChecked():
            s = rf"\b(?:{s})\b"
        try:
            return re.compile(s, re.M | (0 if self.case.isChecked() else re.I))
        except re.error as e:
            self.info.setText(f"Pattern error: {e}")
            return None

    def hits(self) -> list[re.Match]:
        ed, p = self.get(), self.pattern()
        if not ed or not p:
            return []
        t = ed.toPlainText()
        a, b = self._range or (0, len(t))
        out = []
        for m in p.finditer(t, a, b):
            if m.end() > m.start():
                out.append(m)
            if len(out) >= 50000:
                break
        return out

    def search(self, *_) -> None:
        ed = self.get()
        if not ed or not self.isVisible():
            return
        self.info.setText("")
        h = self.hits()
        ed.find_hits = [m.span() for m in h]
        if not self.info.text():
            self.info.setText(f"{len(h)} found" if self.what.text() else "")
        ed._extras()

    def go(self, d: int) -> None:
        ed = self.get()
        self.search()
        if not ed or not ed.find_hits:
            return
        c = ed.textCursor()
        h = ed.find_hits
        if d > 0:
            i = next((k for k, (a, _) in enumerate(h) if a >= c.selectionEnd()), 0)
        else:
            i = next((k for k in range(len(h) - 1, -1, -1) if h[k][1] <= c.selectionStart()), len(h) - 1)
        ed.goto(*h[i], focus=False)
        self.info.setText(f"{i + 1} of {len(h)}")

    def _with(self, m: re.Match) -> str:
        if not self.rx.isChecked():
            return self.repl.text()
        return m.expand(self.repl.text().replace("$0", r"\g<0>"))

    def replace(self) -> None:
        ed = self.get()
        if not ed:
            return
        c = ed.textCursor()
        m = next((m for m in self.hits() if m.span() == (c.selectionStart(), c.selectionEnd())), None)
        if m:
            try:
                c.insertText(self._with(m))
            except (re.error, IndexError) as e:
                self.info.setText(f"Replacement error: {e}")
                return
            ed.setTextCursor(c)
        self.go(1)

    def replace_all(self) -> None:
        ed = self.get()
        h = self.hits()
        if not ed or not h:
            return
        try:
            apply_edits(ed.document(), [Edit(m.start(), m.end(), self._with(m)) for m in h])
        except (re.error, IndexError) as e:
            self.info.setText(f"Replacement error: {e}")
            return
        self.search()
        self.info.setText(f"{len(h)} replaced")
