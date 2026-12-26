"""The tabbed toolbar."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from . import theme


class Button(QToolButton):
    """Shows an action under a text of its own; other places keep the full title."""

    def __init__(self, a: QAction, text: str = "", large: bool = False, label: bool = False):
        super().__init__()
        self.a, self.t = a, text or a.text().rstrip(".")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon if large else Qt.ToolButtonStyle.ToolButtonTextBesideIcon if label else Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setIconSize(QSize(26, 26) if large else QSize(18, 18))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clicked.connect(lambda: a.trigger())
        a.changed.connect(self.sync)
        a.toggled.connect(self.setChecked)
        self.sync()

    def sync(self) -> None:
        a = self.a
        self.setText(self.t)
        self.setIcon(a.icon())
        self.setToolTip(a.toolTip())
        self.setAccessibleName(a.text().rstrip("."))
        self.setEnabled(a.isEnabled())
        self.setCheckable(a.isCheckable())
        self.setChecked(a.isChecked())

    def nextCheckState(self) -> None:
        """The action decides."""


class Group(QWidget):
    """A titled group: large buttons, and small ones in rows of three."""

    def __init__(self, title: str):
        super().__init__()
        self.title = title
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 4, 6, 2)
        v.setSpacing(1)
        self.row = QHBoxLayout()
        self.row.setSpacing(2)
        v.addLayout(self.row, 1)
        t = QLabel(title)
        t.setObjectName("ribbonGroupTitle")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(t)
        self._grid: QGridLayout | None = None
        self._n = 0
        self._rows = 2

    def large(self, a: QAction, text: str = "", menu: QMenu | None = None) -> QToolButton:
        b = Button(a, text, large=True)
        b.setMinimumWidth(54)
        if menu:
            b.setMenu(menu)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self._grid = None
        self.row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        return b

    def small(self, a: QAction | QWidget, text: bool = False, rows: int = 2, span: int = 1) -> QWidget:
        if self._grid is None or rows != self._rows:
            g = QWidget()
            self._grid = QGridLayout(g)
            self._grid.setContentsMargins(0, 0, 0, 0)
            self._grid.setSpacing(1)
            self._n, self._rows = 0, rows
            self.row.addWidget(g, 0, Qt.AlignmentFlag.AlignVCenter)
        if isinstance(a, QAction):
            b = Button(a, label=text)
        else:
            b = a
        self._grid.addWidget(b, self._n % rows, self._n // rows, 1, span, Qt.AlignmentFlag.AlignLeft if text else Qt.AlignmentFlag.AlignCenter)
        self._n += rows * (span - 1) + 1 if span > 1 else 1
        return b

    def rows(self, *lines: list) -> None:
        """Small controls in explicit lines."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        for line in lines:
            h = QHBoxLayout()
            h.setSpacing(1)
            for x in line:
                if isinstance(x, QAction):
                    x = Button(x)
                h.addWidget(x)
            h.addStretch(1)
            v.addLayout(h)
        self._grid = None
        self.row.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)


class Page(QScrollArea):
    """One ribbon tab. Scrolls sideways when the window is narrow."""

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        w = QWidget()
        self.h = QHBoxLayout(w)
        self.h.setContentsMargins(6, 0, 6, 0)
        self.h.setSpacing(0)
        self.h.addStretch(1)
        self.setWidget(w)
        self.viewport().setAutoFillBackground(False)
        w.setAutoFillBackground(False)
        self.arrows = []
        for d, ic in ((-1, "mdi6.chevron-left"), (1, "mdi6.chevron-right")):
            b = QToolButton(self)
            b.setIcon(theme.icon(ic))
            b.setAutoRepeat(True)
            b.setStyleSheet(f"QToolButton {{ background: {theme.C['raised']}; border: 1px solid {theme.C['line']}; }}")
            b.setAccessibleName("Scroll the ribbon " + ("left" if d < 0 else "right"))
            b.clicked.connect(lambda _=False, d=d: self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d * 160))
            b.hide()
            self.arrows.append(b)
        self.horizontalScrollBar().rangeChanged.connect(self._place)
        self.horizontalScrollBar().valueChanged.connect(self._place)

    def group(self, title: str) -> Group:
        g = Group(title)
        if self.h.count() > 1:
            s = QFrame()
            s.setObjectName("ribbonSep")
            s.setFixedWidth(1)
            self.h.insertWidget(self.h.count() - 1, s)
        self.h.insertWidget(self.h.count() - 1, g)
        return g

    def _place(self, *_) -> None:
        sb = self.horizontalScrollBar()
        for b, on, x in zip(self.arrows, (sb.value() > 0, sb.value() < sb.maximum()), (0, self.width() - 20), strict=True):
            b.setGeometry(x, 0, 20, self.height())
            b.setVisible(on)
            b.raise_()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place()

    def wheelEvent(self, e) -> None:
        sb = self.horizontalScrollBar()
        sb.setValue(sb.value() - (e.angleDelta().y() or e.angleDelta().x()))


class Ribbon(QWidget):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("ribbon")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QWidget()
        top.setObjectName("ribbonTop")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.top = QHBoxLayout(top)
        self.top.setContentsMargins(8, 3, 8, 0)
        self.top.setSpacing(2)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setAccessibleName("Ribbon tabs")
        self.left, self.right = QHBoxLayout(), QHBoxLayout()
        for x in (self.left, self.right):
            x.setSpacing(1)
        self.top.addLayout(self.left)
        self.top.addWidget(self.tabs, 1)
        self.top.addLayout(self.right)
        v.addWidget(top)
        self.stack = QStackedWidget()
        self.stack.setFixedHeight(106)
        v.addWidget(self.stack)
        self.pages: dict[str, Page] = {}
        self.tabs.currentChanged.connect(self._go)
        self.tabs.installEventFilter(self)
        self.pinned = True

    def page(self, name: str) -> Page:
        p = Page()
        self.pages[name] = p
        self.stack.addWidget(p)
        self.tabs.addTab(name)
        return p

    def _go(self, i: int) -> None:
        self.stack.setCurrentIndex(i)
        self.changed.emit(self.tabs.tabText(i))

    def select(self, name: str) -> None:
        self.tabs.setCurrentIndex(list(self.pages).index(name))

    def set_pinned(self, on: bool) -> None:
        self.pinned = on
        self.stack.setVisible(on)

    def eventFilter(self, o, e) -> bool:
        if o is self.tabs and e.type() == QEvent.Type.MouseButtonDblClick:
            self.set_pinned(not self.pinned)
            return True
        if o is self.tabs and e.type() == QEvent.Type.MouseButtonRelease and not self.pinned:
            self.stack.setVisible(not self.stack.isVisible())
        return super().eventFilter(o, e)


def swatch(c: str, size: int = 16) -> QIcon:
    p = QPixmap(size, size)
    p.fill(QColor(c))
    q = QPainter(p)
    q.setPen(theme.color("line"))
    q.drawRect(0, 0, size - 1, size - 1)
    q.end()
    return QIcon(p)


COLORS = ["000000", "5B6B7A", "C62828", "D9480F", "A65F00", "1E7B46", "00708F", "1D4ED8", "5B3A9B", "B4155B"]
LIGHTS = ["FFF59D", "FFE0B2", "C8E6C9", "B3E5FC", "E1BEE7", "F8BBD0", "D7DEE4", "FFCCBC"]


def color_menu(parent: QWidget, colors: list[str], pick: Callable[[str], None]) -> QMenu:
    m = QMenu(parent)
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(6, 6, 6, 6)
    g.setSpacing(3)
    for i, c in enumerate(colors):
        b = QToolButton()
        b.setIcon(swatch("#" + c, 20))
        b.setIconSize(QSize(20, 20))
        b.setToolTip("#" + c)
        b.setAccessibleName("Colour #" + c)
        b.clicked.connect(lambda _=False, c=c: (m.close(), pick(c)))
        g.addWidget(b, i // 5, i % 5)
    wa = QWidgetAction(m)
    wa.setDefaultWidget(w)
    m.addAction(wa)

    def other() -> None:
        c = QColorDialog.getColor(QColor("#" + colors[0]), parent)
        if c.isValid():
            pick(c.name()[1:].upper())

    m.addAction("Other colour...", other)
    return m


def drop(title: str, icon: str, menu: QMenu, tip: str = "", large: bool = False, text: bool = False) -> QToolButton:
    """A button that only opens a menu."""
    b = QToolButton()
    b.setText(title)
    b.setIcon(theme.icon(icon))
    b.setProperty("gicon", icon)
    b.setMenu(menu)
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    b.setToolTip(f"<b>{title}</b>" + (f"<br>{tip}" if tip else ""))
    b.setAccessibleName(title)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    b.setIconSize(QSize(26, 26) if large else QSize(18, 18))
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon if large else Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text else Qt.ToolButtonStyle.ToolButtonIconOnly)
    if large:
        b.setMinimumWidth(54)
    return b


__all__ = ["COLORS", "Button", "LIGHTS", "Group", "Page", "QPoint", "Ribbon", "color_menu", "drop", "swatch"]
