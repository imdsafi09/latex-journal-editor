"""Every user command in one table: menus, ribbon, shortcuts and the command palette read it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QWidget

from . import theme


@dataclass
class Command:
    id: str
    title: str
    icon: str
    fn: Callable
    keys: str = ""
    tip: str = ""
    checkable: bool = False
    action: QAction | None = field(default=None, repr=False)


class Commands(QObject):
    def __init__(self, window: QWidget, custom: dict[str, str]):
        super().__init__(window)
        self.w, self.custom = window, custom
        self.all: dict[str, Command] = {}

    def add(self, id: str, title: str, icon: str, fn: Callable, keys: str = "", tip: str = "", checkable: bool = False) -> Command:
        c = Command(id, title, icon, fn, keys, tip, checkable)
        a = QAction(title, self.w)
        a.setCheckable(checkable)
        a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        if checkable:
            a.toggled.connect(fn)
        else:
            a.triggered.connect(lambda *_: fn())
        c.action = a
        self.w.addAction(a)
        self.all[id] = c
        self._dress(c)
        return c

    def keys(self, c: Command) -> str:
        return self.custom.get(c.id, c.keys)

    def _dress(self, c: Command) -> None:
        k = self.keys(c)
        c.action.setShortcuts([QKeySequence(x) for x in k.split("|") if x] if k else [])
        c.action.setIcon(theme.icon(c.icon) if c.icon else theme.icon("mdi6.circle-small"))
        shown = QKeySequence(k.split("|")[0]).toString(QKeySequence.SequenceFormat.NativeText) if k else ""
        c.action.setToolTip(f"<b>{c.title}</b>" + (f"&nbsp;&nbsp;{shown}" if shown else "") + (f"<br>{c.tip}" if c.tip else ""))

    def refresh(self) -> None:
        for c in self.all.values():
            self._dress(c)

    def set_keys(self, id: str, keys: str) -> str:
        """Give a command new keys. Returns the title of a command that already has them, else ''."""
        want = QKeySequence(keys).toString()
        if want:
            for c in self.all.values():
                if c.id != id and any(QKeySequence(x).toString() == want for x in self.keys(c).split("|") if x):
                    return c.title
        c = self.all[id]
        if keys == c.keys:
            self.custom.pop(id, None)
        else:
            self.custom[id] = keys
        self._dress(c)
        return ""

    def __getitem__(self, id: str) -> QAction:
        return self.all[id].action
