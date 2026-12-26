"""Editors for formulas, tables and figures, and the smaller dialogs. Each returns LaTeX; none of them touches a file
except the figure dialog, which copies images into the project."""

from __future__ import annotations

import copy
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..figures import images
from ..latex import format as F
from ..latex import symbols as S
from ..latex.mathtree import Equation, needed_packages, parse_equation
from ..latex.parser import parse, to_plain
from ..tables import model as T
from . import mathview, theme
from .editor import Highlighter


def buttons(d: QDialog, ok: str = "OK", box: QVBoxLayout | None = None) -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    b.button(QDialogButtonBox.StandardButton.Ok).setText(ok)
    b.accepted.connect(d.accept)
    b.rejected.connect(d.reject)
    (box or d.layout()).addWidget(b)
    return b


def note(text: str = "", role: str = "dim") -> QLabel:
    x = QLabel(text)
    x.setWordWrap(True)
    x.setObjectName(role)
    x.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    x.setOpenExternalLinks(True)
    return x


def tool(text: str, icon: str, fn: Callable, tip: str = "", label: bool = False) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip or text)
    b.setAccessibleName(text)
    if icon:
        b.setIcon(theme.icon(icon))
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if label else Qt.ToolButtonStyle.ToolButtonIconOnly if icon else Qt.ToolButtonStyle.ToolButtonTextOnly)
    b.clicked.connect(lambda: fn())
    return b


def ask(parent: QWidget, title: str, text: str, yes: str, no: str = "Cancel", detail: str = "") -> bool:
    m = QMessageBox(parent)
    m.setIcon(QMessageBox.Icon.Question)
    m.setWindowTitle(title)
    m.setText(text)
    m.setInformativeText(detail)
    a = m.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    m.addButton(no, QMessageBox.ButtonRole.RejectRole)
    m.setDefaultButton(a)
    m.exec()
    return m.clickedButton() is a


# -- equations ---------------------------------------------------------------------------
STRUCTURES = [
    ("Fraction", r"\frac{}{}", r"\frac{a}{b}"), ("Superscript", "^", "x^{n}"), ("Subscript", "_", "x_{i}"), ("Square root", r"\sqrt{}", r"\sqrt{x}"), ("n-th root", r"\sqrt[{}]{}", r"\sqrt[n]{x}"),
    ("Sum", r"\sum_{}^{}", r"\sum_{i}^{n}"), ("Product", r"\prod_{}^{}", r"\prod_{i}^{n}"), ("Integral", r"\int_{}^{}", r"\int_{a}^{b}"), ("Double integral", r"\iint_{}", r"\iint_{D}"), ("Contour integral", r"\oint_{}", r"\oint_{C}"),
    ("Limit", r"\lim_{}", r"\lim_{x\to 0}"), ("Derivative", r"\frac{d }{d }", r"\frac{dy}{dx}"), ("Partial derivative", r"\frac{\partial }{\partial }", r"\frac{\partial u}{\partial t}"),
    ("Second derivative", r"\frac{\partial^2 }{\partial ^2}", r"\frac{\partial^2 u}{\partial x^2}"), ("Brackets", r"\left(\right)", r"\left(x\right)"), ("Square brackets", r"\left[\right]", r"\left[x\right]"),
    ("Norm", r"\left\|\right\|", r"\left\|x\right\|"), ("Absolute value", r"\left|\right|", r"\left|x\right|"), ("Binomial", r"\binom{}{}", r"\binom{n}{k}"), ("Cases", r"\begin{cases} & \\ & \end{cases}", r"\begin{cases}a\\b\end{cases}"),
    ("Hat", r"\hat{}", r"\hat{x}"), ("Vector", r"\vec{}", r"\vec{x}"), ("Overline", r"\overline{}", r"\overline{x}"), ("Tilde", r"\tilde{}", r"\tilde{x}"), ("Dot", r"\dot{}", r"\dot{x}"),
    ("Bold", r"\mathbf{}", r"\mathbf{x}"), ("Blackboard", r"\mathbb{}", r"\mathbb{R}"), ("Calligraphic", r"\mathcal{}", r"\mathcal{L}"), ("Text", r"\text{ }", r"\text{if}"), ("Underline", r"\underline{}", r"\underline{x}"),
]
TYPES = [("Inline, in the text", "$"), ("Display", "equation"), ("Several lines, aligned", "align"), ("Several lines, centred", "gather"), ("One long formula on several lines", "multline")]


class Palette(QTabWidget):
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setUsesScrollButtons(True)
        self._grid("Structures", [(tex, name, shown) for name, tex, shown in STRUCTURES], 10, 34)
        for cat, d in S.CATEGORIES.items():
            self._grid(cat, [(k, k, k) for k in d], 16, 28)

    def _grid(self, title: str, items: list[tuple[str, str, str]], per_row: int, size: int) -> None:
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(4, 4, 4, 4)
        g.setSpacing(1)
        dpr = self.devicePixelRatioF()
        for i, (tex, tip, shown) in enumerate(items):
            b = QToolButton()
            try:
                img, _ = mathview.render(shown, 17 if size < 30 else 15, None, None, dpr)
                b.setIcon(QIcon(QPixmap.fromImage(img)))
                b.setIconSize(QSize(min(size + 14, int(img.width() / dpr)), min(size, int(img.height() / dpr))))
            except ValueError:
                b.setText(tip)
            b.setFixedSize(size + 14 if size > 30 else size + 4, size + 2)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, t=tex: self.picked.emit(t))
            g.addWidget(b, i // per_row, i % per_row)
        g.setColumnStretch(per_row, 1)
        g.setRowStretch(len(items) // per_row + 1, 1)
        s = QScrollArea()
        s.setWidget(w)
        s.setWidgetResizable(True)
        s.setFrameShape(QScrollArea.Shape.NoFrame)
        self.addTab(s, title)


class MatrixPick(QMenu):
    def __init__(self, parent, pick: Callable[[str], None]):
        super().__init__("Matrix", parent)
        for env, name in (("bmatrix", "Square brackets"), ("pmatrix", "Round brackets"), ("vmatrix", "Determinant"), ("matrix", "No brackets")):
            m = self.addMenu(name)
            for r, c in ((2, 2), (3, 3), (4, 4), (2, 1), (3, 1), (4, 1), (1, 3), (2, 3), (3, 4)):
                m.addAction(f"{r} x {c}", lambda env=env, r=r, c=c: pick(f"\\begin{{{env}}}" + r" \\ ".join([" & ".join([""] * c)] * r) + f"\\end{{{env}}}"))


class EquationDialog(QDialog):
    def __init__(self, parent, src: str = "", macros: dict | None = None, labels: set[str] | None = None, inline: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Equation")
        self.resize(860, 640)
        self.labels = labels or set()
        self.busy = False
        v = QVBoxLayout(self)
        self.palette_ = Palette()
        self.palette_.setFixedHeight(168)
        v.addWidget(self.palette_)
        self.math = mathview.MathEdit(macros)
        self.palette_.picked.connect(self._pick)
        row = QHBoxLayout()
        v.addLayout(row)
        mb = QToolButton()
        mb.setText("Matrix")
        mb.setIcon(theme.icon("mdi6.matrix"))
        mb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        mb.setMenu(MatrixPick(self, lambda t: self.math.insert_tex(t)))
        mb.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        row.addWidget(mb)
        for t, ic, op in (("Add row", "mdi6.table-row-plus-after", "row+"), ("Add column", "mdi6.table-column-plus-after", "col+"), ("Delete row", "mdi6.table-row-remove", "row-"), ("Delete column", "mdi6.table-column-remove", "col-")):
            row.addWidget(tool(t, ic, lambda op=op: (self.math.matrix_op(op), self.math.setFocus()), t + " in the matrix"))
        row.addSpacing(10)
        row.addWidget(tool("New line", "mdi6.keyboard-return", lambda: (self.math.new_line(), self.math.setFocus()), "New line of the formula (Enter)", True))
        row.addWidget(tool("Alignment point", "mdi6.format-align-middle", lambda: (self.math.type("&"), self.math.setFocus()), "Lines are aligned at this place (&)", True))
        row.addWidget(tool("Undo", "mdi6.undo", self.math.undo))
        row.addWidget(tool("Redo", "mdi6.redo", self.math.redo))
        row.addStretch(1)
        sp = QSplitter(Qt.Orientation.Vertical)
        v.addWidget(sp, 1)
        sp.addWidget(mathview.scroller(self.math))
        self.code = QPlainTextEdit()
        self.code.setFont(theme.mono(11))
        self.code.setAccessibleName("LaTeX source of the formula")
        self.hl = Highlighter(self.code.document())
        sp.addWidget(self.code)
        sp.setSizes([330, 120])
        f = QHBoxLayout()
        v.addLayout(f)
        f.addWidget(QLabel("Type"))
        self.kind = QComboBox()
        for t, k in TYPES:
            self.kind.addItem(t, k)
        f.addWidget(self.kind)
        self.num = QCheckBox("Number")
        self.num.setChecked(True)
        f.addWidget(self.num)
        f.addWidget(QLabel("Label"))
        self.label = QLineEdit()
        self.label.setPlaceholderText("eq:name")
        self.label.setMaximumWidth(220)
        f.addWidget(self.label)
        f.addStretch(1)
        self.info = note("Type the formula. x^2, a/b and \\alpha followed by a space work as you type. Tab goes to the next empty place.")
        v.addWidget(self.info)
        self.box = buttons(self, "Insert" if not src else "Apply")
        self.math.changed.connect(self._from_math)
        self.math.message.connect(self.info.setText)
        self.code.textChanged.connect(self._from_code)
        self.kind.currentIndexChanged.connect(self._type)
        self.num.toggled.connect(self._type)
        self.label.textEdited.connect(self._label)
        QShortcut(QKeySequence("Ctrl+Return"), self, self.accept)
        self.eq = parse_equation(src) if src.strip() else Equation("$" if inline else "equation", [[self.math.eq.lines[0][0]]], [""], [""])
        self.math.set_equation(self.eq)
        self._show()
        self._write()
        self.math.setFocus()

    def _pick(self, t: str) -> None:
        if t in ("^", "_"):
            self.math.type(t)
        else:
            self.math.insert_tex(t)
        self.math.setFocus()

    def _show(self) -> None:
        self.busy = True
        e = self.math.eq
        base = e.env.rstrip("*")
        k = {"\\[": "equation"}.get(base, base)
        self.kind.setCurrentIndex(max(0, self.kind.findData(k)))
        self.num.setEnabled(k != "$")
        self.num.setChecked(k != "$" and not e.env.endswith("*") and e.env != "\\[")
        self.label.setEnabled(self.num.isChecked())
        self.label.setText(next((x for x in e.labels if x), ""))
        self.busy = False

    def _write(self) -> None:
        self.busy = True
        t = self.math.eq.tex()
        if self.code.toPlainText() != t:
            self.code.setPlainText(t)
        self.busy = False

    def _from_math(self) -> None:
        self._show()
        self._write()

    def _from_code(self) -> None:
        if self.busy:
            return
        t = self.code.toPlainText()
        if not F._balanced(t):
            self.info.setText("The braces or environments in the source do not match yet.")
            return
        self.info.setText("")
        try:
            e = parse_equation(t)
        except (ValueError, IndexError, RecursionError):
            return
        self.math._snap()
        self.math.set_equation(e, True)
        self._show()

    def _type(self, *_) -> None:
        if self.busy:
            return
        e, k = self.math.eq, self.kind.currentData()
        if k in ("$", "equation") and (len(e.lines) > 1 or len(e.lines[0]) > 1):
            self.info.setText("The formula has several lines. Join them before you choose a one-line type.")
            return self._show()
        self.math._snap()
        if k == "$":
            e.labels = [""]
        star = "" if self.num.isChecked() or k == "$" and False else "*"
        e.env = "$" if k == "$" else k + star
        if star:
            e.labels = [""] * len(e.lines)
        self._show()
        self._write()
        self.math._lay()
        return None

    def _label(self, s: str) -> None:
        e = self.math.eq
        s = re.sub(r"[{}\\%#~\s,]", "", s)
        e.labels = [s] + e.labels[1:]
        self.info.setText(f"The label {s} already exists." if s in self.labels else "")
        self._write()

    def result_tex(self) -> str:
        return self.code.toPlainText().strip()

    def packages(self) -> list[str]:
        return needed_packages(self.result_tex())

    def accept(self) -> None:
        if not F._balanced(self.result_tex()):
            self.info.setText("The braces or environments in the source do not match. Correct them first.")
            return
        super().accept()


# -- tables ------------------------------------------------------------------------------
class TableDialog(QDialog):
    def __init__(self, parent, table: T.Table | None = None, *, column_pt: float = 0, text_pt: float = 0, cls: str = "", labels: set[str] | None = None, natural_pt: float = 0):
        super().__init__(parent)
        self.setWindowTitle("Table")
        self.resize(1000, 700)
        self.cls = cls
        two = cls in ("IEEEtran", "cas-dc", "revtex4-2")
        w = images.WIDTHS.get(cls, (345, 345))
        self.col_pt, self.text_pt = column_pt or w[1], text_pt or w[0]
        self.natural = natural_pt
        self.new = table is None
        self.t = copy.deepcopy(table) if table else T.Table.new(4, 4)
        self.labels = labels or set()
        self.busy = False
        self.hist: list[T.Table] = []
        v = QVBoxLayout(self)
        bar = QHBoxLayout()
        v.addLayout(bar)
        for t, ic, fn, tip in (
            ("Row", "mdi6.table-row-plus-after", lambda: self._op(lambda t, r, c: t.insert_row(r + 1)), "Insert a row below"), ("Column", "mdi6.table-column-plus-after", lambda: self._op(lambda t, r, c: t.insert_col(c + 1)), "Insert a column to the right"),
            ("Delete row", "mdi6.table-row-remove", lambda: self._op(lambda t, r, c: t.delete_row(r) if t.nrows > 1 else None), ""), ("Delete column", "mdi6.table-column-remove", lambda: self._op(lambda t, r, c: t.delete_col(c) if t.ncols > 1 else None), ""),
            ("Merge", "mdi6.table-merge-cells", self._merge, "Merge the selected cells (multicolumn, multirow)"), ("Split", "mdi6.table-split-cell", lambda: self._op(lambda t, r, c: t.split(r, c)), "Split a merged cell"),
        ):
            bar.addWidget(tool(t, ic, fn, tip, not ic.endswith("remove")))
        bar.addSpacing(8)
        for a, ic in (("l", "mdi6.format-align-left"), ("c", "mdi6.format-align-center"), ("r", "mdi6.format-align-right")):
            bar.addWidget(tool({"l": "Left", "c": "Centre", "r": "Right"}[a], ic, lambda a=a: self._align(a), "Align the selected columns"))
        bar.addWidget(tool("Width", "mdi6.arrow-expand-horizontal", self._width, "Column width", True))
        bar.addWidget(tool("Bold", "mdi6.format-bold", lambda: self._wrap("textbf")))
        bar.addWidget(tool("Italic", "mdi6.format-italic", lambda: self._wrap("textit")))
        bar.addWidget(tool("Undo", "mdi6.undo", self._undo))
        bar.addStretch(1)
        im = QToolButton()
        im.setText("Import")
        im.setIcon(theme.icon("mdi6.import"))
        im.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        im.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        mn = QMenu(im)
        mn.addAction("Excel or CSV file...", self._import)
        mn.addAction("Paste cells from the clipboard", self._paste)
        im.setMenu(mn)
        bar.addWidget(im)
        sp = QSplitter(Qt.Orientation.Vertical)
        v.addWidget(sp, 1)
        self.grid = QTableWidget()
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ContiguousSelection)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.grid.setAccessibleName("Table cells")
        self.grid.cellChanged.connect(self._cell)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        QShortcut(QKeySequence.StandardKey.Paste, self.grid, self._paste, context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence.StandardKey.Delete, self.grid, self._clear, context=Qt.ShortcutContext.WidgetShortcut)
        sp.addWidget(self.grid)
        low = QTabWidget()
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s = QScrollArea()
        s.setWidget(self.pic)
        s.setWidgetResizable(True)
        low.addTab(s, "Preview")
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setFont(theme.mono(10.5))
        self.hl = Highlighter(self.code.document())
        low.addTab(self.code, "LaTeX")
        sp.addWidget(low)
        sp.setSizes([360, 220])
        g = QGridLayout()
        v.addLayout(g)
        self.caption, self.label = QLineEdit(self.t.caption), QLineEdit(self.t.label)
        self.label.setPlaceholderText("tab:name")
        self.style_ = QComboBox()
        self.style_.addItems(["Keep rules", "Booktabs (three rules)", "Grid", "No rules"])
        self.span = QComboBox()
        self.span.addItems(["One column", "Both columns"])
        self.span.setEnabled(two or self.t.float_env.endswith("*"))
        self.size_ = QComboBox()
        for n, c in (("Normal text", ""), ("Small", "\\small"), ("Footnote size", "\\footnotesize"), ("Script size", "\\scriptsize")):
            self.size_.addItem(n, c)
        self.place_ = QComboBox()
        self.place_.addItems(["tb", "t", "b", "htbp", "h", "p"])
        self.place_.setEditable(True)
        self.above = QCheckBox("Caption above")
        for i, (n, x) in enumerate((("Caption", self.caption), ("Label", self.label))):
            g.addWidget(QLabel(n), i, 0)
            g.addWidget(x, i, 1, 1, 3)
        for i, (n, x) in enumerate((("Rules", self.style_), ("Width", self.span))):
            g.addWidget(QLabel(n), i, 4)
            g.addWidget(x, i, 5)
        for i, (n, x) in enumerate((("Text size", self.size_), ("Position", self.place_))):
            g.addWidget(QLabel(n), i, 6)
            g.addWidget(x, i, 7)
        g.addWidget(self.above, 0, 8)
        self.warn = QWidget()
        self.wl = QHBoxLayout(self.warn)
        self.wl.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.warn)
        buttons(self, "Insert" if self.new else "Apply")
        self.caption.textEdited.connect(self._meta)
        self.label.textEdited.connect(self._meta)
        self.style_.activated.connect(self._style)
        for x in (self.span, self.size_, self.place_):
            x.activated.connect(self._meta)
        self.place_.lineEdit().editingFinished.connect(self._meta)
        self.above.toggled.connect(self._meta)
        self._load()

    # -- sync --
    def _load(self) -> None:
        self.busy = True
        t = self.t
        self.grid.clearSpans()
        self.grid.setRowCount(t.nrows)
        self.grid.setColumnCount(t.ncols)
        self.grid.setHorizontalHeaderLabels([f"{chr(65 + j) if j < 26 else j + 1}  {c}" for j, c in enumerate(t.cols)])
        for i, r in enumerate(t.cells):
            for j, c in enumerate(r):
                it = QTableWidgetItem(c.text)
                al = (c.align or t.cols[j]).strip("|@{}! ")[:1]
                it.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | {"c": Qt.AlignmentFlag.AlignHCenter, "r": Qt.AlignmentFlag.AlignRight}.get(al, Qt.AlignmentFlag.AlignLeft))
                self.grid.setItem(i, j, it)
                if (c.rowspan > 1 or c.colspan > 1) and not c.covered:
                    self.grid.setSpan(i, j, c.rowspan, c.colspan)
        self.span.setCurrentIndex(int(t.float_env.endswith("*")))
        self.size_.setCurrentIndex(max(0, self.size_.findData(t.size)))
        self.place_.setEditText(t.placement)
        self.above.setChecked(t.caption_above)
        for x in (self.caption, self.label, self.place_, self.above, self.span):
            x.setEnabled(bool(t.float_env) and (x is not self.span or self.text_pt > self.col_pt + 1))
        self.busy = False
        self._preview()

    def _preview(self) -> None:
        from .visual import VisualEdit

        self.code.setPlainText(self.t.tex())
        dpr = self.devicePixelRatioF()
        host = type("H", (), {"_room": lambda s: 900.0})()
        self.pic.setPixmap(QPixmap.fromImage(VisualEdit._table(host, self.t, 16, dpr)))
        while self.wl.count():
            if w := self.wl.takeAt(0).widget():
                w.deleteLater()
        ad = T.advise(self.t, self.col_pt, self.text_pt, self.natural, self.cls)
        have = self.text_pt if self.t.float_env.endswith("*") else self.col_pt
        need = self.natural or T.estimate_width(self.t)
        x = QLabel(f"The table needs {'' if self.natural else 'about '}{need:.0f} pt and the {'page' if self.t.float_env.endswith('*') else 'column'} is {have:.0f} pt wide." if ad else "")
        x.setObjectName("warn")
        self.wl.addWidget(x)
        for a in ad:
            b = QPushButton(a.text)
            b.clicked.connect(lambda _=False, a=a: self._apply(lambda: T.apply_advice(self.t, a)))
            self.wl.addWidget(b)
        self.wl.addStretch(1)
        self.warn.setVisible(bool(ad))

    def _apply(self, fn: Callable[[], None]) -> None:
        self.hist.append(copy.deepcopy(self.t))
        try:
            fn()
        except (ValueError, IndexError) as e:
            self.hist.pop()
            QMessageBox.information(self, "Table", str(e))
            return
        if self.natural:
            self.natural = 0  # the measured width was of the old table
        self._load()

    def _undo(self) -> None:
        if self.hist:
            self.t = self.hist.pop()
            self.caption.setText(self.t.caption)
            self.label.setText(self.t.label)
            self._load()

    def _sel(self) -> tuple[int, int, int, int]:
        r = self.grid.selectedRanges()
        if r:
            return r[0].topRow(), r[0].leftColumn(), r[0].bottomRow(), r[0].rightColumn()
        a, b = max(0, self.grid.currentRow()), max(0, self.grid.currentColumn())
        return a, b, a, b

    def _op(self, fn) -> None:
        r0, c0, r1, c1 = self._sel()
        ins = fn.__code__.co_names[:1] and fn.__code__.co_names[0].startswith("insert")
        r, c = (r1, c1) if ins else (r0, c0)
        self._apply(lambda: fn(self.t, r, c))
        self.grid.setCurrentCell(min(r, self.t.nrows - 1), min(c, self.t.ncols - 1))

    def _merge(self) -> None:
        a = self._sel()
        if a[0] == a[2] and a[1] == a[3]:
            QMessageBox.information(self, "Merge cells", "Select two or more cells first.")
            return
        self._apply(lambda: self.t.merge(*a))

    def _align(self, a: str) -> None:
        r0, c0, r1, c1 = self._sel()

        def go() -> None:
            for j in range(c0, c1 + 1):
                m = re.match(r"([pmb])(\{.*\})$", self.t.cols[j])
                self.t.cols[j] = a if not m else {"l": r"\raggedright", "c": r"\centering", "r": r"\raggedleft"}[a].join([">{", r"\arraybackslash}"]) + m[0]
            for r in self.t.cells[r0 : r1 + 1]:
                for c in r[c0 : c1 + 1]:
                    if c.align:
                        c.align = a

        self._apply(go)

    def _width(self) -> None:
        _, c0, _, c1 = self._sel()
        s, ok = QInputDialog.getItem(self, "Column width", "Width of the selected columns:", ["Automatic", "2cm", "3cm", "4cm", "0.25\\linewidth", "Fill the rest (tabularx)"], 0, True)
        if not ok:
            return

        def go() -> None:
            for j in range(c0, c1 + 1):
                if s == "Automatic":
                    self.t.cols[j] = "l"
                elif s.startswith("Fill"):
                    self.t.cols[j], self.t.env, self.t.width = "X", "tabularx", self.t.width or "\\linewidth"
                elif re.fullmatch(r"[\d.]*\s*(cm|mm|in|pt|em|\\\w+)", s.strip()):
                    self.t.cols[j] = f"p{{{s.strip()}}}"
                else:
                    raise ValueError("Give a width such as 3cm or 0.25\\linewidth.")
            if self.t.env == "tabularx" and "X" not in self.t.cols:
                self.t.env, self.t.width = "tabular", ""

        self._apply(go)

    def _wrap(self, cmd: str) -> None:
        r0, c0, r1, c1 = self._sel()

        def go() -> None:
            cs = [c for r in self.t.cells[r0 : r1 + 1] for c in r[c0 : c1 + 1] if c.text.strip()]
            on = not all(c.text.startswith(f"\\{cmd}{{") and c.text.endswith("}") for c in cs)
            for c in cs:
                c.text = f"\\{cmd}{{{c.text}}}" if on else c.text[len(cmd) + 2 : -1]

        self._apply(go)

    def _clear(self) -> None:
        r0, c0, r1, c1 = self._sel()

        def go() -> None:
            for r in self.t.cells[r0 : r1 + 1]:
                for c in r[c0 : c1 + 1]:
                    c.text = ""

        self._apply(go)

    def _cell(self, i: int, j: int) -> None:
        if self.busy:
            return
        s = self.grid.item(i, j).text()
        c = self.t.cells[i][j]
        if s == c.text:
            return
        # Plain signs are escaped; LaTeX that the user typed stays
        if not re.search(r"[\\$]", s):
            s = T.escape(s)
        if not F._balanced(s) or re.search(r"(?<!\\)&", s):
            QMessageBox.information(self, "Table", "The braces in this cell do not match.")
            s = c.text
        self.hist.append(copy.deepcopy(self.t))
        c.text = s
        self.natural = 0
        self.busy = True
        self.grid.item(i, j).setText(s)
        self.busy = False
        self._preview()

    def _meta(self, *_) -> None:
        if self.busy:
            return
        t = self.t
        t.caption, t.label = self.caption.text(), re.sub(r"[{}\\%#~\s,]", "", self.label.text())
        if t.float_env:
            t.float_env = t.float_env.rstrip("*") + ("*" if self.span.currentIndex() else "")
            t.placement = re.sub(r"[^htbpH!]", "", self.place_.currentText())
        t.size, t.caption_above = self.size_.currentData(), self.above.isChecked()
        self._preview()

    def _style(self, i: int) -> None:
        if i:
            self._apply(lambda: self.t.set_style(("", "booktabs", "grid", "none")[i]))

    def _take(self, n: T.Table) -> None:
        def go() -> None:
            for k in ("caption", "label", "float_env", "placement", "caption_above", "size"):
                setattr(n, k, getattr(self.t, k))
            self.t = n

        self._apply(go)

    def _import(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Import a table", "", "Tables (*.xlsx *.xlsm *.csv *.tsv *.txt)")
        if not f:
            return
        p = Path(f)
        try:
            if p.suffix.lower().startswith(".xls"):
                names = T.sheets(p)
                s = names[0]
                if len(names) > 1:
                    s, ok = QInputDialog.getItem(self, "Excel", "Sheet:", names, 0, False)
                    if not ok:
                        return
                self._take(T.from_excel(p, s))
            else:
                self._take(T.from_csv(p))
        except Exception as e:
            QMessageBox.warning(self, "Import a table", f"{p.name} could not be read.\n{e}")

    def _paste(self) -> None:
        from PySide6.QtWidgets import QApplication

        s = QApplication.clipboard().text()
        if not s.strip():
            return
        n = T.from_text(s)
        if n.nrows == n.ncols == 1 and self.grid.currentItem():
            self.grid.currentItem().setText(n.cells[0][0].text)
            return
        r0, c0, _, _ = self._sel()

        def go() -> None:
            while self.t.nrows < r0 + n.nrows:
                self.t.insert_row(self.t.nrows)
            while self.t.ncols < c0 + n.ncols:
                self.t.insert_col(self.t.ncols)
            for i, r in enumerate(n.cells):
                for j, c in enumerate(r):
                    self.t.cells[r0 + i][c0 + j].text = c.text

        self._apply(go)

    def _menu(self, q) -> None:
        m = QMenu(self)
        for t, f in (("Insert row above", lambda t, r, c: t.insert_row(r)), ("Insert row below", lambda t, r, c: t.insert_row(r + 1)), ("Insert column left", lambda t, r, c: t.insert_col(c)), ("Insert column right", lambda t, r, c: t.insert_col(c + 1))):
            m.addAction(t, lambda f=f: self._apply(lambda: f(self.t, self._sel()[0], self._sel()[1])))
        m.addSeparator()
        m.addAction("Merge cells", self._merge)
        m.addAction("Clear", self._clear)
        m.exec(self.grid.viewport().mapToGlobal(q))

    def result_tex(self) -> str:
        return self.t.tex()

    def accept(self) -> None:
        if self.grid.state() == QAbstractItemView.State.EditingState:
            self.grid.setCurrentCell(-1, -1)
        if not F._balanced(self.t.caption):
            QMessageBox.information(self, "Table", "The braces in the caption do not match.")
            return
        super().accept()


# -- figures -----------------------------------------------------------------------------
class FigureDialog(QDialog):
    """One image or a grid of subfigures."""

    FILTER = "Images (*.pdf *.png *.jpg *.jpeg *.eps *.svg *.tif *.tiff);;All files (*)"

    def __init__(self, parent, project, cls: str = "", files: list[Path] | None = None, labels: set[str] | None = None, packages: set[str] | None = None, base: Path | None = None):
        super().__init__(parent)
        self.setWindowTitle("Figure")
        self.resize(820, 640)
        self.setAcceptDrops(True)
        self.p, self.cls, self.labels = project, cls, labels or set()
        self.pkgs = packages or set()
        self.base = base or (project.main.parent if project.main else project.root)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        v.addLayout(top)
        top.addWidget(tool("Add images", "mdi6.image-plus", self._add, "Add image files. You can also drop them here.", True))
        top.addWidget(tool("Project images", "mdi6.folder-image", self._from_project, "Use an image that is already in the project", True))
        top.addWidget(tool("Remove", "mdi6.delete-outline", self._del, "", True))
        top.addWidget(tool("Move up", "mdi6.arrow-up", lambda: self._move(-1)))
        top.addWidget(tool("Move down", "mdi6.arrow-down", lambda: self._move(1)))
        top.addStretch(1)
        sp = QSplitter()
        v.addWidget(sp, 1)
        self.list = QTableWidget(0, 3)
        self.list.setHorizontalHeaderLabels(["Image", "Caption of the part", "Label of the part"])
        self.list.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.list.verticalHeader().setDefaultSectionSize(56)
        self.list.setIconSize(QSize(72, 50))
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setAccessibleName("Images")
        self.list.itemChanged.connect(lambda _: self._draw())
        sp.addWidget(self.list)
        self.pic = QLabel()
        self.pic.setMinimumWidth(300)
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pic.setObjectName("paper")
        sp.addWidget(self.pic)
        sp.setSizes([480, 330])
        f = QFormLayout()
        v.addLayout(f)
        self.caption, self.label = QLineEdit(), QLineEdit()
        self.label.setPlaceholderText("fig:name")
        f.addRow("Caption", self.caption)
        f.addRow("Label", self.label)
        h = QHBoxLayout()
        self.width_ = QDoubleSpinBox()
        self.width_.setRange(0.1, 1.0)
        self.width_.setSingleStep(0.05)
        self.width_.setValue(1.0)
        self.width_.setSuffix(" of the width")
        self.star = QCheckBox("Both columns")
        w = images.WIDTHS.get(cls, (1, 1))
        self.star.setVisible(w[0] > w[1] + 1)
        self.per = QSpinBox()
        self.per.setRange(1, 6)
        self.per.setValue(2)
        self.per.setPrefix("Images per row: ")
        self.place_ = QLineEdit("tb")
        self.place_.setMaximumWidth(80)
        for x in (self.width_, self.star, self.per, QLabel("Position"), self.place_):
            h.addWidget(x)
        h.addStretch(1)
        f.addRow("Layout", h)
        self.msg = note("", "warn")
        v.addWidget(self.msg)
        self.bb = buttons(self, "Insert")
        for x in (self.width_, self.per):
            x.valueChanged.connect(self._draw)
        self.star.toggled.connect(self._draw)
        self.files: list[Path] = []
        for p in files or []:
            self.add(p)
        self._draw()

    def add(self, p: Path) -> None:
        self.files.append(p)
        r = self.list.rowCount()
        self.list.blockSignals(True)
        self.list.insertRow(r)
        it = QTableWidgetItem(p.name)
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
        it.setToolTip(str(p))
        if (im := images.thumbnail(p, 144)) is not None:
            it.setIcon(QIcon(QPixmap.fromImage(im)))
        self.list.setItem(r, 0, it)
        self.list.setItem(r, 1, QTableWidgetItem(""))
        self.list.setItem(r, 2, QTableWidgetItem(""))
        self.list.blockSignals(False)
        if not self.label.text():
            self.label.setText(F.next_label(self.labels, "fig", p.stem))
        self._draw()

    def _add(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(self, "Add images", str(self.p.root), self.FILTER)
        for f in fs:
            self.add(Path(f))

    def _from_project(self) -> None:
        fs = [p for p in self.p.files() if p.suffix.lower() in images.VECTOR | {".png", ".jpg", ".jpeg"} and p != self.p.pdf]
        if not fs:
            self.msg.setText("The project has no images yet.")
            return
        n, ok = QInputDialog.getItem(self, "Project images", "Image:", [self.p.rel(p) for p in fs], 0, False)
        if ok:
            self.add(self.p.root / n)

    def _del(self) -> None:
        for r in sorted({i.row() for i in self.list.selectedIndexes()}, reverse=True):
            self.list.removeRow(r)
            del self.files[r]
        self._draw()

    def _move(self, d: int) -> None:
        r = self.list.currentRow()
        if not 0 <= r + d < len(self.files):
            return
        self.list.blockSignals(True)
        for c in range(3):
            a, b = self.list.takeItem(r, c), self.list.takeItem(r + d, c)
            self.list.setItem(r, c, b)
            self.list.setItem(r + d, c, a)
        self.files[r], self.files[r + d] = self.files[r + d], self.files[r]
        self.list.blockSignals(False)
        self.list.selectRow(r + d)
        self._draw()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.add(Path(u.toLocalFile()))

    def _draw(self, *_) -> None:
        from PySide6.QtGui import QPainter

        self.per.setVisible(len(self.files) > 1)
        self.width_.setVisible(len(self.files) <= 1)
        for c in (1, 2):
            self.list.setColumnHidden(c, len(self.files) <= 1)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.files))
        msgs = []
        w = images.WIDTHS.get(self.cls, (345, 345))
        full = w[0] if self.star.isChecked() else w[1]
        each = full * (self.width_.value() if len(self.files) == 1 else 0.96 / self.per.value())
        for p in self.files:
            i = images.info(p)
            d = images.effective_dpi(i, each)
            if i.error:
                msgs.append(f"{p.name}: {i.error}")
            elif 0 < d < 300:
                msgs.append(f"{p.name} has {d:.0f} dpi at this size. Journals ask for at least 300 dpi.")
            if p.suffix.lower() == ".svg":
                msgs.append(f"{p.name} is converted to PDF. It stays a vector image.")
            elif p.suffix.lower() in (".tif", ".tiff"):
                msgs.append(f"{p.name} is converted to PNG, because pdfLaTeX cannot read TIFF.")
        if len(self.files) > 1 and "subfigure" in self.pkgs:
            msgs.append("The project uses the obsolete subfigure package, which conflicts with subcaption.")
        self.msg.setText("\n".join(msgs))
        if not self.files:
            self.pic.setText("Add an image or drop files here")
            return
        W = 290
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(W * dpr), int(380 * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(theme.QColor("white"))
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        n = 1 if len(self.files) == 1 else self.per.value()
        cw = (W - 20) * (self.width_.value() if n == 1 and len(self.files) == 1 else 0.96 / n)
        y = 10.0
        ft = QFont("Times New Roman")
        ft.setPixelSize(11)
        q.setFont(ft)
        for r in range(0, len(self.files), n):
            row, h = self.files[r : r + n], 0.0
            for k, p in enumerate(row):
                im = images.thumbnail(p, int(cw * dpr))
                ih = cw * im.height() / im.width() if im else 40
                x = 10 + (W - 20 - cw) / 2 if n == 1 else 10 + k * (W - 20) / n
                if im:
                    q.drawImage(theme_rect(x, y, cw, ih), im)
                else:
                    q.drawRect(theme_rect(x, y, cw, ih))
                    q.drawText(theme_rect(x, y, cw, ih), Qt.AlignmentFlag.AlignCenter, p.suffix.upper()[1:] + ": no preview")
                if len(self.files) > 1:
                    cap = self.list.item(r + k, 1).text() if self.list.item(r + k, 1) else ""
                    q.drawText(theme_rect(x, y + ih + 2, cw, 14), Qt.AlignmentFlag.AlignHCenter, f"({chr(97 + r + k)}) {to_plain(cap)}")
                    ih += 18
                h = max(h, ih)
            y += h + 6
        q.end()
        self.pic.setPixmap(pm)

    def take_files(self) -> list[str]:
        """Copy images from outside into the project and convert what LaTeX cannot read. Returns names for \\includegraphics."""
        out = []
        dirs = [d for d in ("figures", "figs", "images", "img", "graphics") if (self.base / d).is_dir()]
        target = self.base / (dirs[0] if dirs else "figures")
        for p in self.files:
            ext = p.suffix.lower()
            if p.is_relative_to(self.p.root) and ext not in (".svg", ".tif", ".tiff"):
                out.append(Path(__import__("os").path.relpath(p, self.base)).as_posix())
                continue
            target.mkdir(parents=True, exist_ok=True)
            name = re.sub(r"[^\w\-]+", "_", p.stem)
            new = {".svg": ".pdf", ".tif": ".png", ".tiff": ".png"}.get(ext, ext)
            q, k = target / (name + new), 2
            while q.exists():
                if new == ext and q.read_bytes() == p.read_bytes():
                    break
                q, k = target / f"{name}_{k}{new}", k + 1
            if not q.exists():
                if ext == ".svg":
                    images.svg_to_pdf(p, q)
                elif ext in (".tif", ".tiff"):
                    from PIL import Image

                    with Image.open(p) as im:
                        im.save(q, dpi=im.info.get("dpi", (300, 300)))
                else:
                    shutil.copy2(p, q)
            out.append(q.relative_to(self.base).as_posix())
        return out

    def result_tex(self) -> tuple[str, tuple[str, ...]]:
        names = self.take_files()
        clean = lambda s: re.sub(r"[{}\\%#~\s,]", "", s)
        cell = lambda r, c: self.list.item(r, c).text() if self.list.item(r, c) else ""
        sub = [(cell(i, 1), clean(cell(i, 2))) for i in range(len(names))] if len(names) > 1 else None
        w = self.width_.value()
        return F.figure(names, width="\\linewidth" if w == 1 else f"{w:g}\\linewidth", caption=self.caption.text(), label=clean(self.label.text()), placement=re.sub(r"[^htbpH!]", "", self.place_.text()),
                        star=self.star.isChecked(), sub=sub, per_row=self.per.value(), sub_pkg="subfig" if "subfig" in self.pkgs or self.cls == "IEEEtran" and "subcaption" not in self.pkgs else "subcaption")

    def accept(self) -> None:
        texts = [self.caption.text()] + [self.list.item(i, 1).text() for i in range(self.list.rowCount())]
        if not all(F._balanced(t) for t in texts):
            self.msg.setText("The braces in a caption do not match.")
            return
        super().accept()


def theme_rect(x, y, w, h):
    from PySide6.QtCore import QRectF

    return QRectF(x, y, w, h)


# -- pickers -----------------------------------------------------------------------------
class Picker(QDialog):
    """A filtered list. ``rows``: (value, title, detail)."""

    def __init__(self, parent, title: str, rows: list[tuple[str, str, str]], many: bool = False, options: list[tuple[str, str]] | None = None, ok: str = "Insert"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(640, 480)
        v = QVBoxLayout(self)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Search")
        self.find.setClearButtonEnabled(True)
        v.addWidget(self.find)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if many else QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setWordWrap(True)
        for val, t, d in rows:
            it = QListWidgetItem(t + (f"\n{d}" if d else ""))
            it.setData(Qt.ItemDataRole.UserRole, val)
            self.list.addItem(it)
        v.addWidget(self.list, 1)
        self.opt = QComboBox()
        for t, d in options or []:
            self.opt.addItem(t, d)
        if options:
            h = QHBoxLayout()
            h.addWidget(QLabel("Insert as"))
            h.addWidget(self.opt, 1)
            v.addLayout(h)
        buttons(self, ok)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        self.find.textChanged.connect(self._filter)
        self.find.installEventFilter(self)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.find.setFocus()

    def eventFilter(self, o, e) -> bool:
        if e.type() == e.Type.KeyPress and e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self.list.keyPressEvent(e)
            return True
        return super().eventFilter(o, e)

    def _filter(self, s: str) -> None:
        ws = s.lower().split()
        first = None
        for i in range(self.list.count()):
            it = self.list.item(i)
            on = all(w in (it.text() + it.data(Qt.ItemDataRole.UserRole)).lower() for w in ws)
            it.setHidden(not on)
            if on and first is None:
                first = i
        if first is not None and (not self.list.currentItem() or self.list.currentItem().isHidden()):
            self.list.setCurrentRow(first)

    def values(self) -> list[str]:
        return [i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems() if not i.isHidden()]


class Form(QDialog):
    """A few named fields. ``fields``: name -> (label, widget)."""

    def __init__(self, parent, title: str, fields: dict[str, tuple[str, QWidget]], text: str = "", ok: str = "Apply", warn: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        v = QVBoxLayout(self)
        if text:
            v.addWidget(note(text))
        f = QFormLayout()
        v.addLayout(f)
        self.w = {k: w for k, (_, w) in fields.items()}
        for lab, w in fields.values():
            f.addRow(lab, w)
        if warn:
            v.addWidget(note(warn, "warn"))
        buttons(self, ok)

    def get(self, k: str):
        w = self.w[k]
        if isinstance(w, QComboBox):
            return w.currentData() if w.currentData() is not None and not w.isEditable() else w.currentText()
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        return w.value() if hasattr(w, "value") else w.text()


def combo(items: list[tuple[str, object]] | list[str], current=None, editable: bool = False) -> QComboBox:
    c = QComboBox()
    for i in items:
        c.addItem(*i) if isinstance(i, tuple) else c.addItem(i, i)
    c.setEditable(editable)
    if current is not None:
        k = c.findData(current)
        if k >= 0:
            c.setCurrentIndex(k)
        elif editable:
            c.setEditText(str(current))
    return c


__all__ = ["QTimer", "parse", "EquationDialog", "FigureDialog", "Form", "Picker", "TableDialog", "ask", "buttons", "combo", "note", "tool"]
