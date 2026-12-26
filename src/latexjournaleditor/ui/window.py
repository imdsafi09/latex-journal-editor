"""The main window."""

from __future__ import annotations

import base64
import re
import shutil
import time
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QFileSystemWatcher,
    QObject,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..build.engine import Builder, BuildResult
from ..build.synctex import SyncTeX
from ..core import paths
from ..core.diagnostics import Diagnostic, Severity
from ..core.fsutil import decode, read_text, write_text
from ..core.settings import Settings
from ..latex import format as F
from ..latex import lint
from ..latex.edits import Edit
from ..latex.structure import words
from ..latex.visual import aux_numbers
from ..project import archive
from ..project.history import History, Recovery
from ..project.model import META, TEXT_EXTS, Project
from ..project.review import Review
from ..texenv import detect as tx
from ..texenv.packages import PackageManager
from . import bars, jobs, theme
from .actions import Actions
from .commands import Commands
from .dialogs import Form, Picker, ask, combo, tool
from .panels import (
    AiPanel,
    CompareDialog,
    Explorer,
    GitPanel,
    HistoryPanel,
    Log,
    Outline,
    Problems,
    ReviewPanel,
    Search,
)
from .pdfview import PdfPanel
from .ribbon import Button
from .tab import MODES, Buffer, Tab


class Bridge(QObject):
    """Lets a build thread ask a question in the window and wait for the answer."""

    ask = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.closed = False  # a closed window asks nothing: nobody could answer, and the thread would wait forever
        self.ask.connect(self._answer, Qt.ConnectionType.BlockingQueuedConnection)

    def _answer(self, box) -> None:
        if not self.closed:
            box["answer"] = box["fn"]()

    def __call__(self, fn):
        if self.closed:
            return None
        box = {"fn": fn}
        self.ask.emit(box)
        return box.get("answer")


class Notice(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("notice")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 5, 6, 5)
        self.t = QLabel()
        self.t.setWordWrap(True)
        self.t.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        h.addWidget(self.t, 1)
        self.acts = QHBoxLayout()
        h.addLayout(self.acts)
        h.addWidget(tool("Close", "mdi6.close", self.hide))
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def show_(self, text: str, kind: str, actions: list) -> None:
        self.t.setText(text)
        self.setProperty("kind", kind)
        self.style().polish(self)
        while self.acts.count():
            self.acts.takeAt(0).widget().deleteLater()
        for name, fn in actions:
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, fn=fn: (self.hide(), fn()))
            self.acts.addWidget(b)
        self.show()
        self.timer.stop()
        if not actions and kind != "error":
            self.timer.start(9000 if kind == "warning" else 6000)


class Title(QWidget):
    """Title line of a panel, with buttons to detach and close it."""

    def __init__(self, d: QDockWidget):
        super().__init__()
        self.setObjectName("dockTitle")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 1, 3, 1)
        h.setSpacing(0)
        h.addWidget(QLabel(d.windowTitle()))
        h.addStretch(1)
        for t, ic, fn in (("Detach or dock this panel", "mdi6.dock-window", lambda: d.setFloating(not d.isFloating())), ("Close this panel", "mdi6.close", d.close)):
            b = tool(t, ic, fn)
            b.setProperty("gicon", ic)
            b.setIconSize(QSize(13, 13))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            h.addWidget(b)


class Start(QWidget):
    """Shown while no file is open."""

    def __init__(self, w):
        super().__init__()
        self.w = w
        out = QHBoxLayout(self)
        out.addStretch(1)
        x = QWidget()
        x.setMaximumWidth(760)
        x.setMinimumWidth(480)
        out.addWidget(x, 6)
        out.addStretch(1)
        v = QVBoxLayout(x)
        v.addStretch(1)
        t = QLabel(APP_NAME)
        t.setObjectName("h1")
        v.addWidget(t)
        self.tex = QLabel()
        self.tex.setWordWrap(True)
        v.addWidget(self.tex)
        self.get = QPushButton("Install LaTeX...")
        self.get.clicked.connect(w.install_tex)
        v.addWidget(self.get, 0, Qt.AlignmentFlag.AlignLeft)
        v.addSpacing(14)
        cols = QHBoxLayout()
        cols.setSpacing(36)
        v.addLayout(cols)
        qa, qb = QWidget(), QWidget()
        a, b = QVBoxLayout(qa), QVBoxLayout(qb)
        for q in (a, b):
            q.setContentsMargins(0, 0, 0, 0)
            q.setSpacing(3)
        cols.addWidget(qa, 2, Qt.AlignmentFlag.AlignTop)
        cols.addWidget(qb, 3, Qt.AlignmentFlag.AlignTop)
        h = QLabel("Start")
        h.setObjectName("h2")
        a.addWidget(h)
        for id in ("new", "open_folder", "import", "convert", "templates", "samples"):
            a.addWidget(Button(w.cmd[id], label=True))
        a.addStretch(1)
        h = QLabel("Recent projects")
        h.setObjectName("h2")
        b.addWidget(h)
        self.recent = QVBoxLayout()
        self.recent.setSpacing(1)
        b.addLayout(self.recent)
        b.addStretch(1)
        v.addStretch(2)

    def refresh(self) -> None:
        d = self.w.dist
        self.tex.setText(f"LaTeX: {d.name}" if d else "No LaTeX installation was found. You can edit without it; to make PDFs, install the private TeX Live.")
        self.tex.setObjectName("dim" if d else "warn")
        self.tex.style().polish(self.tex)
        self.get.setVisible(d is None)
        while self.recent.count():
            self.recent.takeAt(0).widget().deleteLater()
        rs = [Path(r) for r in self.w.settings.get("recent") if Path(r).exists()][:9]
        for r in rs:
            q = QToolButton()
            q.setText(r.name)
            q.setIcon(theme.icon("mdi6.folder-outline", "accent"))
            q.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            q.setToolTip(str(r))
            q.clicked.connect(lambda _=False, r=r: self.w.open_path(r))
            self.recent.addWidget(q)
        if not rs:
            x = QLabel("Projects that you open appear here.")
            x.setObjectName("dim")
            self.recent.addWidget(x)


class Window(QMainWindow, Actions):
    def __init__(self, settings: Settings | None = None):
        super().__init__()
        self.settings = settings or Settings()
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.resize(1440, 900)
        self.setDockOptions(QMainWindow.DockOption.AllowNestedDocks | QMainWindow.DockOption.AllowTabbedDocks)
        self.project: Project | None = None
        self.history: History | None = None
        self.review: Review | None = None
        self.buffers: dict[Path, Buffer] = {}
        self.dist = tx.detect(self.settings.get("tex.distribution"))
        self.sync: SyncTeX | None = None
        self.last: BuildResult | None = None
        self.job: jobs.Job | None = None
        self.build_ds: list[Diagnostic] = []
        self.lint_ds: list[Diagnostic] = []
        self.compliance = None
        self.bibkeys: set[str] | None = None
        self._bibsig: tuple = ()
        self._again = False
        self._quiet = False
        self._nums: tuple[dict, dict] = ({}, {})
        self.windows: dict[str, QWidget] = {}
        self.bridge = Bridge(self)
        self.recovery = Recovery(paths.sub("recovery"))
        self.cmd = Commands(self, self.settings.get("shortcuts"))
        bars.commands(self)
        self._docks()
        self._center()
        self._status()
        self.timers = {}
        for name, ms, fn, once in (("lint", 450, self.recheck, True), ("ribbon", 160, self._context, True), ("tree", 500, self._trees, True), ("auto", 1500, self._auto_build, True), ("recover", 30000, self._recover, False), ("snap", 600000, lambda: self.snapshot(), False), ("save", 2500, self._autosave, True)):
            t = self.timers[name] = QTimer(self, singleShot=once, interval=ms)
            t.timeout.connect(fn)
        self.watch = QFileSystemWatcher(self)
        self.watch.fileChanged.connect(self._disk)
        self.apply_settings()
        self._default_layout()
        self._restore_layout()
        self._refresh_all()
        QTimer.singleShot(0, self._startup)

    # ===== construction =====
    def _docks(self) -> None:
        self.docks: dict[str, QDockWidget] = {}
        L, R, B = Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea
        self.explorer, self.outline = Explorer(self), Outline(self)
        self.problems, self.journal, self.log, self.search = Problems(self), Problems(self, True), Log(self), Search(self)
        self.pdf = PdfPanel()
        self.pdf.view.message = "Build the project to see the PDF (F5)"
        self.review_panel, self.history_panel, self.git, self.ai = ReviewPanel(self), HistoryPanel(self), GitPanel(self), AiPanel(self)
        for k, t, wd, area in (("explorer", "Files", self.explorer, L), ("outline", "Outline", self.outline, L), ("pdf", "PDF", self.pdf, R), ("review", "Review", self.review_panel, R), ("history", "Versions", self.history_panel, R), ("git", "Git", self.git, R), ("ai", "Assistant", self.ai, R),
                               ("problems", "Problems", self.problems, B), ("journal", "Journal check", self.journal, B), ("log", "Build log", self.log, B), ("search", "Search", self.search, B)):
            d = QDockWidget(t, self)
            d.setObjectName(k)
            d.setWidget(wd)
            d.setTitleBarWidget(Title(d))
            self.addDockWidget(area, d)
            self.docks[k] = d
            d.visibilityChanged.connect(lambda on, k=k: on and QTimer.singleShot(0, lambda: self._shown(k)))
        self.docks["pdf"].visibilityChanged.connect(lambda _: self._pdf_toggle())
        self.setCorner(Qt.Corner.BottomRightCorner, R)
        self.setCorner(Qt.Corner.BottomLeftCorner, L)
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.pdf.view.clicked.connect(self.sync_inverse)

    def _pdf_toggle(self) -> None:
        a = self.cmd["pdf"]
        a.blockSignals(True)
        a.setChecked(not self.docks["pdf"].isHidden())
        a.blockSignals(False)

    def _shown(self, k: str) -> None:
        if self._quiet or not self.docks[k].isVisible():
            return
        if k in ("history", "git", "ai", "review"):
            getattr(self, {"review": "review_panel", "history": "history_panel"}.get(k, k)).refresh()

    def _default_layout(self, show: tuple = ("explorer", "outline", "pdf", "problems", "journal", "log", "search")) -> None:
        d = self.docks
        self._quiet = True
        L, R, B = Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea
        # Hidden while they are arranged: Qt leaves stray tab bars behind otherwise
        for x in d.values():
            x.setFloating(False)
            x.hide()
        for ks, area in ((("explorer", "outline"), L), (("pdf", "review", "history", "git", "ai"), R), (("problems", "journal", "log", "search"), B)):
            for k in ks:
                self.removeDockWidget(d[k])
                self.addDockWidget(area, d[k])
        self.splitDockWidget(d["explorer"], d["outline"], Qt.Orientation.Vertical)
        for a, bs in (("pdf", ("review", "history", "git", "ai")), ("problems", ("journal", "log", "search"))):
            for b in bs:
                self.tabifyDockWidget(d[a], d[b])
        for k in show:
            d[k].show()
        d["pdf"].raise_()
        d["problems"].raise_()
        w = self.width()
        self.resizeDocks([d["explorer"], d["pdf"]], [int(w * 0.16), int(w * 0.37)], Qt.Orientation.Horizontal)
        self.resizeDocks([d["problems"]], [170], Qt.Orientation.Vertical)
        for b in self.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
            b.setDrawBase(False)
        self._quiet = False

    def _center(self) -> None:
        self.ribbon = bars.ribbon(self)
        self.recent_menu.aboutToShow.connect(self._recent)
        self.setMenuWidget(self.ribbon)
        x = QWidget()
        v = QVBoxLayout(x)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.notice = Notice()
        v.addWidget(self.notice)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("files")
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.start = Start(self)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.start)
        self.stack.addWidget(self.tabs)
        v.addWidget(self.stack, 1)
        self.setCentralWidget(x)

    def _status(self) -> None:
        s = self.statusBar()
        self.st_where, self.st_pos, self.st_err, self.st_eng = QLabel(), QLabel(), QToolButton(), QLabel()
        self.st_bar = QProgressBar()
        self.st_bar.setRange(0, 0)
        self.st_bar.setMaximumWidth(120)
        self.st_bar.hide()
        self.st_msg = QLabel()
        self.st_err.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.st_err.clicked.connect(lambda: self.show_dock("problems"))
        self.st_err.setAccessibleName("Number of problems")
        s.addWidget(self.st_err)
        s.addWidget(self.st_where, 1)
        for x in (self.st_msg, self.st_bar, self.st_eng, self.st_pos):
            s.addPermanentWidget(x)

    def apply_settings(self) -> None:
        s = self.settings
        self.timers["auto"].setInterval(s.get("build.auto_delay_ms"))
        self.timers["recover"].start(s.get("autosave.seconds") * 1000)
        self.timers["snap"].start(s.get("snapshot.minutes") * 60000)
        for k, v in (("auto", s.get("build.auto")), ("dark", s.get("theme") == "dark")):
            self.cmd[k].blockSignals(True)
            self.cmd[k].setChecked(v)
            self.cmd[k].blockSignals(False)
        for b in self.buffers.values():
            b.hl.reload()
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            for e in t.views():
                e.apply_settings()
            if t.vis:
                t.vis.restyle()

    def set_theme(self, name: str) -> None:
        self.settings.set("theme", name)
        theme.apply(QApplication.instance(), name)
        self.cmd.refresh()
        for b in self.findChildren(QToolButton):
            if n := b.property("gicon"):
                b.setIcon(theme.icon(n))
        self.apply_settings()
        self.pdf.view.viewport().update()
        self._refresh_all()

    def set_dark(self, on: bool) -> None:
        self.set_theme("dark" if on else "light")

    # ===== messages =====
    def say(self, text: str, kind: str = "info", actions: list | None = None) -> None:
        self.notice.show_(text, kind, actions or [])

    def clip(self, s: str) -> None:
        QApplication.clipboard().setText(s)

    def need_project(self) -> bool:
        if not self.project:
            self.say("Open or create a project first.")
        return bool(self.project)

    # ===== tabs and files =====
    def tab(self) -> Tab | None:
        t = self.tabs.currentWidget()
        return t if isinstance(t, Tab) else None

    def path(self) -> Path | None:
        t = self.tab()
        return t.path if t else None

    def tab_of(self, p: Path) -> Tab | None:
        return next((self.tabs.widget(i) for i in range(self.tabs.count()) if self.tabs.widget(i).path == p), None)

    def open_file(self, f: Path) -> Tab | None:
        f = Path(f).resolve()
        if t := self.tab_of(f):
            self.tabs.setCurrentWidget(t)
            return t
        if f.suffix.lower() not in TEXT_EXTS | {".ltx", ".log", ".aux", ".blg", ".csv", ".json", ".yml", ".yaml", ".py", ".dtx", ".ins"}:
            if f.suffix.lower() == ".pdf":
                self.pdf.view.load(f)
                self.show_dock("pdf")
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))
            return None
        try:
            if f.stat().st_size > 30 << 20:
                self.say(f"{f.name} is larger than 30 MB and is not opened as text.", "warning")
                return None
            inside = self.project if self.project and f.is_relative_to(self.project.root) else None
            b = Buffer(f, inside)
        except OSError as e:
            self.say(f"{f.name} could not be opened: {e}", "error")
            return None
        self.buffers[f] = b
        t = Tab(b, self.settings, self.dist.find if self.dist else None)
        t.code.open_link.connect(self._link)
        t.code.jump_to_pdf.connect(self.sync_forward)
        t.moved.connect(self._cursor)
        t.edit_object.connect(self.edit_object)
        t.refused.connect(lambda m: self.say(m, "warning"))
        t.mode_changed.connect(lambda m: self.cmd[m].setChecked(True))
        b.changed.connect(self.later)
        b.doc.modificationChanged.connect(lambda _, t=t: self._title(t))
        i = self.tabs.addTab(t, f.name)
        self.tabs.setTabToolTip(i, str(f))
        self.watch.addPath(str(f))
        self.stack.setCurrentWidget(self.tabs)
        self.tabs.setCurrentWidget(t)
        self.marks()
        t.code.setFocus()
        return t

    def _title(self, t: Tab) -> None:
        i = self.tabs.indexOf(t)
        if i >= 0:
            self.tabs.setTabText(i, t.path.name + (" *" if t.buf.dirty else ""))
        self._caption()

    def _caption(self) -> None:
        n = self.project.root.name if self.project else ""
        p = self.path()
        self.setWindowTitle(" - ".join(x for x in ((p.name if p else ""), n, APP_NAME) if x))

    def _tab_changed(self, _i: int) -> None:
        t = self.tab()
        self.stack.setCurrentWidget(self.tabs if t else self.start)
        if not t:
            self.start.refresh()
        else:
            self.cmd[t.mode].setChecked(True)
            for x in ("visual", "hybrid"):
                self.cmd[x].setEnabled(t.is_tex)
            self.cmd["split"].blockSignals(True)
            self.cmd["split"].setChecked(bool(t.code2))
            self.cmd["split"].blockSignals(False)
            self._numbers_to(t)
        self._caption()
        self.recheck()
        self.timers["ribbon"].start()

    def close_tab(self, i: int | None = None) -> bool:
        i = self.tabs.currentIndex() if i is None or isinstance(i, bool) else i
        t = self.tabs.widget(i)
        if not t:
            return True
        if t.buf.dirty and not self._ask_save([t]):
            return False
        self._drop_tab(t)
        return True

    def _drop_tab(self, t: Tab) -> None:
        self.recovery.clear(t.path)
        t.buf.close()
        self.watch.removePath(str(t.path))
        self.buffers.pop(t.path, None)
        self.tabs.removeTab(self.tabs.indexOf(t))
        t.deleteLater()

    def _ask_save(self, ts: list[Tab]) -> bool:
        """True to go on. Saves or gives up the changes as the user decides."""
        m = QMessageBox(QMessageBox.Icon.Question, "Save", f"Save the changes in {', '.join(t.path.name for t in ts[:8])}?", parent=self)
        s = m.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        n = m.addButton("Do not save", QMessageBox.ButtonRole.DestructiveRole)
        m.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        m.setDefaultButton(s)
        m.exec()
        if m.clickedButton() is s:
            return all(self._save(t) for t in ts)
        return m.clickedButton() is n

    def close_paths(self, f: Path) -> None:
        for p in [p for p in self.buffers if p == f or p.is_relative_to(f)]:
            t = self.tab_of(p)
            if t.buf.dirty:
                self._save(t)
            self._drop_tab(t)

    def renamed(self, old: str, new: str) -> None:
        p = self.project
        if p.config.main == old:
            p.config.main = new
            p.config.save(p.root)
        self.project_changed()
        self.say(f"Renamed to {new}. References to {old} in the source are not changed; the problem list shows them.")

    def step_tab(self, d: int) -> None:
        if n := self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + d) % n)

    def _save(self, t: Tab) -> bool:
        try:
            self._mine = str(t.path)
            t.buf.save()
            self.recovery.clear(t.path)
            if str(t.path) not in self.watch.files():
                self.watch.addPath(str(t.path))
            return True
        except OSError as e:
            self.say(f"{t.path.name} could not be saved: {e}. Your text is still in the editor.", "error", [("Save as...", self.save_as)])
            return False

    def save(self) -> None:
        t = self.tab()
        if t and self._save(t) and self.settings.get("build.auto"):
            self.timers["auto"].start()

    def save_all(self) -> bool:
        return all([self._save(self.tabs.widget(i)) for i in range(self.tabs.count()) if self.tabs.widget(i).buf.dirty])

    def save_as(self) -> None:
        t = self.tab()
        if not t:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Save as", str(t.path))
        if f:
            write_text(Path(f), t.text(), t.buf.fmt)
            if Path(f).resolve() != t.path:
                self.open_file(Path(f))
            else:
                t.buf.reload()
            self.explorer.refresh()

    def _autosave(self) -> None:
        if self.settings.get("autosave.on"):
            self.save_all()

    def _recover(self) -> None:
        for p, b in self.buffers.items():
            if b.dirty:
                try:
                    self.recovery.store(p, b.text)
                except OSError as e:
                    self.say(f"The recovery copy could not be written: {e}", "warning")
                    return

    _mine = ""

    def _disk(self, s: str) -> None:
        """Another program changed an open file."""
        QTimer.singleShot(250, lambda: self._disk2(Path(s)))

    def _disk2(self, p: Path) -> None:
        b = self.buffers.get(p)
        if not b:
            return
        if not p.is_file():
            b.doc.setModified(True)
            return self.say(f"{p.name} was deleted or moved outside LaTeX Journal Editor. The text is still here; save to write it again.", "warning")
        if str(p) not in self.watch.files():
            self.watch.addPath(str(p))
        t = decode(p.read_bytes())[0]
        if t in (b.disk, b.text):
            return None
        if not b.dirty:
            b.reload()
            return self.say(f"{p.name} was changed by another program and has been loaded again.")
        b.disk = t
        return self.say(f"{p.name} was changed by another program, and you have unsaved changes.", "warning", [("Compare", lambda: CompareDialog(self, t, b.text, (f"{p.name}: on disk", f"{p.name}: in the editor")).show()), ("Load from disk", b.reload), ("Keep mine", lambda: self._save(self.tab_of(p)))])

    def reload_all(self) -> None:
        for p, b in self.buffers.items():
            if p.is_file():
                b.reload()
        self.project_changed()

    # ===== projects =====
    def open_path(self, p: Path | str) -> None:
        p = Path(p)
        if not p.exists():
            return self.say(f"{p} does not exist.", "warning")
        if p.suffix.lower() == ".zip":
            return self.import_zip(p)
        if p.suffix.lower() == ".galley":  # a small file that points to its folder
            p = p.parent
        if p.is_dir():
            return self.open_project(p)
        if not self.project or not p.resolve().is_relative_to(self.project.root):
            if p.suffix.lower() in (".tex", ".ltx", ".bib"):
                if not self.open_project(self._root_of(p), p):
                    return None
        self.open_file(p)
        return None

    @staticmethod
    def _root_of(p: Path) -> Path:
        """The project a file belongs to: a folder above that is already a project, else its own folder."""
        for d in list(p.resolve().parents)[:4]:
            if (d / META / "project.json").is_file():
                return d
        return p.resolve().parent

    def open_project(self, root: Path, file: Path | None = None) -> bool:
        root = Path(root).resolve()
        if self.project and self.project.root == root:
            return True
        if not self.close_project():
            return False
        try:
            self.project = Project(root)
            if file and file.suffix.lower() == ".tex" and not self.project.config.main and file.resolve() in self.project.mains():
                self.project.main = file.resolve()
            (root / META).mkdir(exist_ok=True)
            self.history, self.review = History(root), Review(root)
        except (OSError, RuntimeError) as e:
            self.project = None
            self.say(f"The folder could not be opened: {e}", "error")
            return False
        except Exception as e:  # a damaged history database must not lock the manuscript away
            self.history, self.review = None, Review(root)
            self.say(f"The version history of this project cannot be read ({e}). Everything else works.", "warning")
        self.settings.add_recent(str(root))
        c = self.project.config
        self.engine.setCurrentIndex(max(0, self.engine.findData(c.engine)))
        self.bibtool.setCurrentIndex(max(0, self.bibtool.findData(c.bib)))
        self.build_ds, self.last, self.compliance = [], None, None
        self.journal.show_list([])
        if self.project.main:
            self.open_file(self.project.main)
        self._load_result()
        self._refresh_all()
        self.snapshot("")
        if not self.project.main and not file:
            self.say("This folder has no main .tex file yet. Create one, or choose it in Files.")
        return True

    def close_project(self) -> bool:
        ts = [self.tabs.widget(i) for i in range(self.tabs.count())]
        d = [t for t in ts if t.buf.dirty]
        if d and not self._ask_save(d):
            return False
        self.stop_build()
        for t in ts:
            self._drop_tab(t)
        for w in self.windows.values():
            w.close()
        self.windows.clear()
        self.project = self.history = self.review = self.sync = None
        self.pdf.view.load(None)
        self.build_ds, self.lint_ds = [], []
        self._refresh_all()
        return True

    def set_main(self, f: Path) -> None:
        p = self.project
        p.main, p.config.main = Path(f).resolve(), p.rel(f)
        p.config.save(p.root)
        self.project_changed()
        self._load_result()

    def project_changed(self) -> None:
        """Files were added, removed or renamed."""
        p = self.project
        if p:
            if p.main and not p.main.is_file():
                p.main = p.find_main()
            self.explorer.refresh()
            self.later()

    def _refresh_all(self) -> None:
        self.explorer.refresh()
        self._trees()
        self.recheck()
        for k, x in (("review", self.review_panel), ("history", self.history_panel), ("git", self.git), ("ai", self.ai)):
            if self.docks[k].isVisible() or not self.project:
                x.refresh()
        self.start.refresh()
        self._caption()
        self.st_eng.setText(self.dist.name if self.dist else "No LaTeX")

    def snapshot(self, name: str = "") -> None:
        if self.history and self.project:
            h = self.history
            try:
                if name:
                    self.save_all()
                    h.take(name, "before")
                else:
                    jobs.start(lambda j: (h.take("", "auto"), h.prune()), None, lambda m, d: self.st_msg.setText("Version not saved: " + m))
            except Exception as e:
                self.say(f"The version could not be saved: {e}", "warning")

    def new_project(self, template: str = "") -> None:
        from .managers import NewProject

        d = NewProject(self, self.settings, template if isinstance(template, str) else "")
        if d.exec() and self.open_project(d.root):
            self.project_file(quiet=True)

    def project_file(self, quiet: bool = False) -> None:
        """A small file in the project folder. A double click on it in Explorer opens the project."""
        if not self.project:
            return self.say("Open a project first.")
        f = self.project.root / f"{self.project.root.name}.galley"
        try:
            write_text(f, "LaTeX Journal Editor project. Open this file to open the folder it is in.\n")
        except OSError as e:
            return self.say(f"The file could not be written: {e}", "warning")
        if not quiet:
            self.say(f"{f.name} was added to the folder. Double-click it to open this project.")
        return None

    def open_file_dialog(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Open", str(self.project.root if self.project else Path.home()), "LaTeX and projects (*.tex *.bib *.cls *.sty *.bst *.galley);;ZIP project (*.zip);;All files (*)")
        if f:
            self.open_path(f)

    def open_folder_dialog(self) -> None:
        if d := QFileDialog.getExistingDirectory(self, "Open project folder", str(self.project.root.parent if self.project else Path.home())):
            self.open_project(Path(d))

    def import_zip(self, f: Path | None = None) -> None:
        if not isinstance(f, Path):
            s, _ = QFileDialog.getOpenFileName(self, "Import ZIP project", "", "ZIP (*.zip)")
            if not s:
                return
            f = Path(s)
        dest, k = f.with_suffix(""), 2
        while dest.exists():
            dest, k = f.with_name(f"{f.stem}-{k}"), k + 1
        d = QFileDialog.getExistingDirectory(self, f"Folder in which {dest.name} is created", str(f.parent))
        if not d:
            return
        dest = Path(d) / dest.name
        while dest.exists():
            dest, k = dest.with_name(f"{f.stem}-{k}"), k + 1
        jobs.start(lambda j: archive.import_any(f, dest), lambda r: self.open_project(r), lambda m, _: self.say(f"The ZIP file was not imported: {m}", "error"))

    def export_zip(self) -> None:
        if not self.need_project():
            return
        r = self.project.root
        f, _ = QFileDialog.getSaveFileName(self, "Export project", str(r.parent / f"{r.name}.zip"), "ZIP (*.zip)")
        if f:
            self.save_all()
            n = archive.export_zip(r, Path(f))
            self.say(f"{n} files written to {f}.", "info", [("Show", lambda: self.reveal(Path(f)))])

    def submission(self) -> None:
        if not self.need_project():
            return
        self.save_all()
        p = self.project
        files, probs = archive.submission_files(p)
        d = Picker(self, "Submission package", [(n, n, "") for _, n in files], ok="Save ZIP...")
        d.find.hide()
        if probs:
            from .dialogs import note

            d.layout().insertWidget(1, note("\n".join(probs), "warn"))
        if not d.exec():
            return
        f, _ = QFileDialog.getSaveFileName(self, "Submission package", str(p.root.parent / f"{p.root.name}-submission.zip"), "ZIP (*.zip)")
        if f:
            got, probs = archive.export_submission(p, Path(f))
            self.say(f"{len(got)} files written to {f}." + (f" Please check: {'; '.join(probs)}" if probs else ""), "warning" if probs else "info", [("Show", lambda: self.reveal(Path(f)))])

    @staticmethod
    def reveal(p: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.parent if p.is_file() else p)))

    def save_as_template(self) -> None:
        from ..templates.library import Library

        if not self.need_project():
            return
        n, ok = QInputDialog.getText(self, "Save as template", "Name of the template:", text=self.project.root.name)
        if ok and n.strip():
            self.save_all()
            p = self.project
            jobs.start(lambda j: Library().add(p.root, n.strip(), "Own template", origin="your project", sample=p.rel(p.main) if p.main else ""), lambda s: self.say(f"{s.name} is in the template library."), lambda m, _: self.say(m, "error"))

    def open_sample(self) -> None:
        d = paths.samples_dir()
        if not d:
            return self.say("The sample projects are not installed.")
        s = Picker(self, "Sample projects", [(x.name, x.name.replace("-", " ").capitalize(), "") for x in sorted(d.iterdir()) if x.is_dir()], ok="Copy and open")
        if not s.exec() or not s.values():
            return None
        n = s.values()[0]
        dest, k = paths.sub("samples") / n, 2
        while dest.exists():
            dest, k = dest.with_name(f"{n}-{k}"), k + 1
        shutil.copytree(d / n, dest, ignore=shutil.ignore_patterns("_build", ".galley"))
        self.open_project(dest)
        return None

    def _recent(self) -> None:
        self.recent_menu.clear()
        for r in self.settings.get("recent"):
            self.recent_menu.addAction(r, lambda r=r: self.open_path(r))

    # ===== navigation =====
    def goto(self, f: str | Path, a: int, b: int | None = None) -> None:
        if t := self.open_file(Path(f)):
            t.goto(a, b)

    def find_rel(self, name: str) -> Path | None:
        if not name:
            return None
        p = Path(name)
        for b in ([self.project.root, *([self.project.main.parent] if self.project.main else [])] if self.project else []):
            if (b / p).is_file():
                return (b / p).resolve()
        if p.is_file():
            return p.resolve()
        return next((f for f in self.project.files() if f.name == p.name), None) if self.project else None

    def open_rel(self, name: str) -> None:
        if f := self.find_rel(name):
            self.open_file(f)

    def goto_line(self, name: str, line: int, pos: int = -1) -> None:
        f = self.find_rel(name)
        if not f:
            return self.say(f"{name} is not part of the project.")
        if t := self.open_file(f):
            bl = t.buf.doc.findBlockByNumber(max(0, line - 1))
            a = pos if bl.position() <= pos <= bl.position() + bl.length() else bl.position()
            t.goto(a)
        return None

    def goto_dialog(self) -> None:
        if t := self.tab():
            n, ok = QInputDialog.getInt(self, "Go to line", "Line:", t.code.line(), 1, t.buf.doc.blockCount())
            if ok:
                t.goto(t.buf.doc.findBlockByNumber(n - 1).position())

    def goto_label(self, k: str) -> None:
        for f in self.project.tex_files():
            if ps := self.project.parsed(f)[1].labels.get(k):
                return self.goto(f, ps[0])
        return self.say(f"No label {k} in the project.")

    def goto_definition(self) -> None:
        if t := self.tab():
            self._link(t.selection()[1])

    def _link(self, pos: int) -> None:
        """Follow the reference, citation or file name at a position."""
        from ..latex import specs
        from ..latex.parser import Macro

        t = self.tab()
        if not t or not t.is_tex or not self.project:
            return
        d = self.doc()
        n = d.node_at(pos) or (d.node_at(pos - 1) if pos else None)
        for x in ([n, *n.ancestors()] if n else []):
            if not isinstance(x, Macro) or not x.mand:
                continue
            g = x.mand[-1]
            i = max(0, min(pos - g.inner_start, len(g.inner)))
            key = (g.inner[:i].rsplit(",", 1)[-1] + g.inner[i:].split(",", 1)[0]).strip()
            if x.name in specs.REF:
                return self.goto_label(key)
            if x.name in specs.CITE:
                return self._goto_key(key)
            if x.name in ("input", "include", "subfile") and (f := self.project.resolve_tex(key, t.path.parent)):
                self.open_file(f)
                return None
            if x.name == "includegraphics" and (f := self.project.resolve_image(key, t.path.parent)):
                self.open_file(f)
                return None
            if x.name == "label":
                uses = [(f, p) for f in self.project.tex_files() for k, p in self.project.parsed(f)[1].refs if k == key]
                if not uses:
                    return self.say(f"{key} is not referenced yet.")
                k = next((i for i, u in enumerate(uses) if u[0] == t.path and u[1] > pos), 0)
                return self.goto(*uses[k])
            if x.name in ("href", "url"):
                return self.open_url(x.arg())
        return None

    def _goto_key(self, key: str) -> None:
        from ..biblio.bibtex import parse_bib

        for b in self.project.bib_files():
            if e := next((e for e in parse_bib(self.project.text(b)).entries if e.key == key), None):
                return self.goto(b, e.start, e.start)
        for f in self.project.tex_files():
            if key in (it := self.project.parsed(f)[1].bibitems):
                return self.goto(f, it[key])
        return self.say(f"No bibliography entry {key}.")

    def find(self, replace: bool) -> None:
        if t := self.tab():
            if t.mode == "visual":
                t.set_mode("hybrid")
            t.bar.open(replace)

    def find_all(self) -> None:
        self.show_dock("search")
        if (t := self.tab()) and (s := t.text()[slice(*t.selection())]) and "\n" not in s:
            self.search.what.setText(s)
        self.search.what.setFocus()
        self.search.what.selectAll()

    def palette_(self) -> None:
        rows = [(c.id, c.title.rstrip("."), self.cmd.keys(c).split("|")[0]) for c in self.cmd.all.values() if c.id != "palette"]
        d = Picker(self, "Commands", rows, ok="Run")
        if d.exec() and d.values():
            a = self.cmd[d.values()[0]]
            QTimer.singleShot(0, a.trigger)

    # ===== editing helpers =====
    def undo(self) -> None:
        self._history("undo")

    def redo(self) -> None:
        self._history("redo")

    def _history(self, how: str) -> None:
        t = self.tab()
        if not t:
            return
        c = QTextCursor(t.buf.doc)
        t._sync = True
        getattr(t.buf.doc, how)(c)
        t._sync = False
        if t.vis and t.mode != "source":
            t.vis.after_change((c.position(),) * 2, False)
        if t.mode != "visual":
            t.code.goto(c.position(), None, False)

    def focus_do(self, name: str) -> None:
        x = QApplication.focusWidget()
        if not hasattr(x, name) and (t := self.tab()):
            x = t.active
        if hasattr(x, name):
            getattr(x, name)()

    def comment_lines(self) -> None:
        t = self.tab()
        if t:
            if t.mode == "visual":
                t.set_mode("source")
            (t.active if t.active is not t.vis else t.code).toggle_comment()

    def wrap(self, env: str, needs: tuple = ()) -> None:
        t = self.tab()
        if t:
            s = t.text()[slice(*t.selection())]
            pre = f"\\begin{{{env}}}\n"
            if not F._balanced(s):
                return self.say("The selection cuts through an environment.", "warning")
            self.do(F.insert, f"{pre}{s}\n\\end{{{env}}}", len(pre) + len(s), needs=needs, block=True)
        return None

    def cls_options(self) -> list[str]:
        p = self.project
        return F.class_options(p.parsed(p.main)[0]) if p and p.main else []

    def column_break(self) -> None:
        o, c = self.cls_options(), self.cls()
        if "twocolumn" in o or c == "cas-dc" or c == "IEEEtran" and "onecolumn" not in o and not any("draftcls" in x for x in o) or c == "revtex4-2" and "preprint" not in o:
            self.do(F.insert, "\\newpage", block=True)
        else:
            self.say("The document has one column. Use a page break.")

    def line_numbers(self) -> None:
        def f(doc):
            pk = F.packages(doc)
            if "lineno" in pk:
                m = re.search(r"^\\linenumbers[^\n]*\n?", doc.text, re.M)
                x = pk["lineno"]
                es = [Edit(x.start, min(x.end + 1, len(doc.text)), "")] if x.arg().strip() == "lineno" else []
                return F.Change(es + ([Edit(m.start(), m.end(), "")] if m else []))
            return F.Change([*F.ensure_package(doc, "lineno"), *F.preamble_line(doc, r"\\linenumbers", "\\linenumbers")])

        self.main_do(f)

    def include_dialog(self) -> None:
        if self.need_project():
            used = set(self.project.tex_files())
            fs = [f for f in self.project.files() if f.suffix.lower() == ".tex" and f not in used]
            if not fs:
                return self.say("The project has no other .tex file. Create one in Files first.")
            d = Picker(self, "Include a file", [(str(f), self.project.rel(f), "") for f in fs])
            if d.exec() and d.values():
                self.insert_input(Path(d.values()[0]))
        return None

    def editor_menu(self, m: QMenu, ed, pos) -> None:
        t = self.tab()
        if not t:
            return
        # Undo in the standard menu acts on the wrong document in the visual view
        for a in m.actions():
            if a.objectName() in ("edit-undo", "edit-redo"):
                m.removeAction(a)
        first = m.actions()[0] if m.actions() else None

        def add(*xs) -> None:
            for x in xs:
                if isinstance(x, str):
                    m.insertAction(first, self.cmd[x])
                else:
                    q = QMenu(m)
                    a = q.addAction(x[0], x[1])
                    a.setParent(m)
                    m.insertAction(first, a)
            m.insertSeparator(first)

        if t.is_tex:
            p = t.selection()[1]
            line = t.buf.doc.findBlock(p).blockNumber() + 1
            fixes = [f for d in self.lint_ds if d.line == line and (f := self.quick_fix(d))]
            if fixes:
                add(*fixes)
            if self.enclosing(*t.selection())[0]:
                add("edit_here")
            add("goto_def", "to_pdf", "comment")
            if t.selection()[0] != p:
                add(("Improve with the assistant...", lambda: self.show_dock("ai")))

    def quick_fix(self, d: Diagnostic) -> tuple[str, object] | None:
        f = self.find_rel(d.file)
        if not f or d.source != "lint":
            return None
        if fx := d.data.get("fix"):
            s, a, b = fx
            return "Correct this", lambda: self.edit_file(f, [Edit(a, b, s)])
        if d.data.get("near") and d.data.get("key"):
            k, n, pos = d.data["key"], d.data["near"], d.data["pos"]

            def go() -> None:
                t = self.project.text(f)
                i = t.find(k, pos)
                if i >= 0:
                    self.edit_file(f, [Edit(i, i + len(k), n)])

            return f"Replace {k} with {n}", go
        if d.code == "file":
            return None
        return None

    # ===== live state =====
    def later(self) -> None:
        for k in ("lint", "tree", "ribbon"):
            self.timers[k].start()
        if self.settings.get("build.auto"):
            self.timers["auto"].start()
        if self.settings.get("autosave.on"):
            self.timers["save"].start()

    def recheck(self) -> None:
        """Problems in the open files, found without building."""
        ds: list[Diagnostic] = []
        t = self.tab()
        find = self.dist.find if self.dist else None
        if self.project:
            p = self.project
            try:
                sig = tuple((str(b), hash(p.text(b))) for b in p.bib_files())
                if sig != self._bibsig or self.bibkeys is None:
                    self._bibsig, self.bibkeys = sig, lint.bib_keys(p)
                for f in dict.fromkeys([*p.tex_files(), *([t.path] if t and t.is_tex and t.buf.project else [])]):
                    ds += lint.check_file(p, f, find, self.bibkeys)
            except OSError:
                pass
        self.lint_ds = ds
        self._show_problems()

    def _show_problems(self) -> None:
        # A build message about a line that the live check already explains is not repeated
        seen = {(Path(d.file).name, d.line) for d in self.lint_ds if d.severity == Severity.ERROR}
        every = self.lint_ds + [d for d in self.build_ds if d.severity != Severity.ERROR or (Path(d.file).name, d.line) not in seen]
        self.problems.show_list(every)
        n = [sum(d.severity == s for d in every) for s in (Severity.ERROR, Severity.WARNING)]
        self.st_err.setText(f"{n[0]} error{'s' * (n[0] != 1)}, {n[1]} warning{'s' * (n[1] != 1)}")
        self.st_err.setIcon(theme.icon("mdi6.close-circle" if n[0] else "mdi6.alert" if n[1] else "mdi6.check-circle", "error" if n[0] else "warning" if n[1] else "ok"))
        for p, b in self.buffers.items():
            mine = [d for d in every if d.file and self._same(d.file, p)]
            for i in range(self.tabs.count()):
                if self.tabs.widget(i).buf is b:
                    for e in self.tabs.widget(i).views():
                        e.set_diagnostics(mine)

    def _same(self, name: str, p: Path) -> bool:
        if not self.project:
            return Path(name).name == p.name
        return name == self.project.rel(p) or (self.project.root / name) == p or Path(name) == p

    def _trees(self) -> None:
        self.outline.refresh()
        if self.docks["review"].isVisible():
            self.review_panel.refresh()
        self.marks()

    def marks(self) -> None:
        """Comments and tracked changes in the open files."""
        r, p = self.review, self.project
        for f, b in self.buffers.items():
            t = self.tab_of(f)
            if not t:
                continue
            out = []
            if r and p and f.is_relative_to(p.root):
                rel, s = p.rel(f), b.text
                out = [(*x, "comment") for c in r.comments if c.file == rel and not c.resolved and (x := c.locate(s))]
                if r.tracking:
                    out += [(h.b0, h.b1, "change") for h in r.changes(rel, s)]
            for e in t.views():
                if e.marks != out:
                    e.marks = out
                    e._extras()
            if t.vis and t.vis.marks != out:
                t.vis.marks = out
                t.vis.viewport().update()

    def _cursor(self) -> None:
        self.timers["ribbon"].start()

    def _context(self) -> None:
        """Ribbon and status line follow the cursor."""
        t = self.tab()
        if not t:
            self.st_where.setText("")
            self.st_pos.setText("")
            return
        a, b = t.selection()
        bl = t.buf.doc.findBlock(b)
        self.st_pos.setText(f"Line {bl.blockNumber() + 1}, column {b - bl.position() + 1}" + (f"  ({b - a} selected)" if b > a else ""))
        if not t.is_tex:
            self.st_where.setText("")
            return
        d = self.doc()
        w = F.where(d, b)
        names = {m.name for m in w.macros}
        for id in ("bold", "italic", "underline", "typewriter"):
            self.cmd[id].setChecked(bool({F.INLINE[id], F.MATH_INLINE.get(id)} & names) or id == "italic" and "emph" in names)
        inside = w.section.startswith("=")
        i = self.head.findData(w.section[1:]) if inside else 0
        self.head.setCurrentIndex(max(i, 0))
        ok = not w.preamble and not w.verbatim
        for id in ("cite", "xref", "footnote", "bullets", "numbers", "table", "figure", "newsection", "quote", "listing", "pagebreak", "toc"):
            self.cmd[id].setEnabled(ok and not w.math)
        for id in ("equation", "inline_math", "bold", "italic", "sub", "super"):
            self.cmd[id].setEnabled(ok)
        k = self.enclosing(a, b)[0]
        self.cmd["edit_here"].setEnabled(bool(k))
        self.cmd["number_math"].setEnabled(k == "math")
        part = ["Preamble"] if w.preamble else [e for e in w.envs if e != "document"]
        if w.math and k == "math" and not part:
            part = ["formula"]
        sec = ""
        best = -1
        from ..latex.parser import to_plain

        for m in d.macros("section", "subsection", "subsubsection"):
            if best < m.start <= b:
                best, sec = m.start, to_plain(m.arg())
        self.st_where.setText("  ›  ".join(x for x in [sec[:60], *part] if x))

    # ===== build =====
    def _on_missing(self, dist, line):
        """Packages that a build misses. The user decides, always for an installation that is not ours."""
        how = self.settings.get("tex.install_missing")
        repo = self.settings.get("tex.repository")
        refused: set[str] = set()

        def fn(files: list[str]) -> list[str]:
            files = [f for f in files if f not in refused]
            if not files or how == "never":
                return []
            pm = PackageManager(dist, repo)
            try:
                prov = pm.provider_of(files)
            except Exception as e:
                line(f"The package server cannot be asked: {e}")
                refused.update(files)
                return []
            names = sorted(set(prov.values()))
            if not names:
                refused.update(files)
                return []
            if how == "ask" or not dist.private:
                text = f"The document needs {', '.join(files)}. Install {', '.join(names)}?"
                if not self.bridge(lambda: ask(self, "Missing packages", text, "Install", "Not now", f"From {repo} into {dist.name}, {dist.bindir}")):
                    refused.update(files)
                    return []
            return pm.install(names, line)

        return fn

    def build(self, force: bool = False, quiet: bool = False) -> None:
        force = force is True
        p = self.project
        if not p or not p.main:
            return self.say("Open a project with a main .tex file first." if not p else "Choose the main file: right-click it in Files.")
        if not self.dist:
            return self.say("No LaTeX installation was found.", "warning", [("Install LaTeX...", self.install_tex)])
        if self.job and self.job.running:
            self._again = True
            return None
        if not self.save_all():
            return None
        self.log.t.clear()
        s, dist = self.settings, self.dist
        j = self.job = jobs.Job("Building")
        j.text.connect(self.log.t.appendPlainText)
        j.ended.connect(self._build_ended)
        self.st_bar.show()
        self.st_msg.setText("Building")
        self.cmd["build"].setEnabled(False)
        root, main = p.root, p.main

        def work(j):
            b = Builder(Project(root, main), dist, timeout=s.get("build.timeout"), max_passes=s.get("build.max_passes"), memory_mb=s.get("build.memory_mb"), on_line=j.text.emit, on_missing=self._on_missing(dist, j.text.emit), token=j.token)
            r = b.build(force)
            sy = SyncTeX.load(r.pdf.with_suffix(".synctex"), main.parent) if r.pdf else None
            return root, r, sy

        jobs.start(work, lambda x: self._built(*x, quiet), lambda m, d: (self.log.t.appendPlainText(d), self.say(f"The build stopped: {m}", "error")), job=j)
        return None

    def _build_ended(self) -> None:
        self.st_bar.hide()
        self.cmd["build"].setEnabled(True)
        if self._again:
            self._again = False
            QTimer.singleShot(50, lambda: self.build(quiet=True))

    def _built(self, root: Path, r: BuildResult, sy: SyncTeX | None, quiet: bool = False) -> None:
        if not self.project or self.project.root != root:
            return
        self.last, self.build_ds = r, r.diagnostics
        if r.pdf:
            self.sync = sy or self.sync
            self.pdf.view.load(r.pdf)
        if r.cancelled:
            self.st_msg.setText("Stopped")
        elif r.timed_out:
            self.st_msg.setText("Timeout")
            self.say(f"The build was stopped after {self.settings.get('build.timeout')} seconds. A loop in a macro is a common cause.", "error")
        else:
            self.st_msg.setText(f"{r.pages} pages, {r.engine}, {r.seconds:.1f} s" + (" (nothing changed)" if r.cached else "") if r.ok else "Build failed")
        self.st_msg.setToolTip(r.engine_reason)
        if r.installed:
            self.say(f"Installed: {', '.join(r.installed)}.")
        self._numbers()
        self._show_problems()
        if not r.ok and not r.cancelled and not quiet:
            self.show_dock("problems")
            if r.errors and not r.timed_out:
                e = r.errors[0]
                self.say(e.message + (f" ({Path(e.file).name}, line {e.line})" if e.line else ""), "error", [("Go there", lambda: self.goto_line(e.file, e.line))] if e.line and e.file else [])
        if r.ok:
            self.snapshot()
        return

    def _numbers(self) -> None:
        self._nums = ({}, {})
        p = self.project
        if p and p.main:
            for f in p.build_dir.rglob("*.aux") if p.build_dir.is_dir() else []:
                try:
                    a, b = aux_numbers(read_text(f))
                    self._nums[0].update(a)
                    self._nums[1].update(b)
                except OSError:
                    pass
        for i in range(self.tabs.count()):
            self._numbers_to(self.tabs.widget(i))

    def numbers(self) -> tuple[dict, dict]:
        return self._nums

    def _numbers_to(self, t: Tab) -> None:
        if t.vis and (t.vis.labels, t.vis.cites) != self._nums:
            t.vis.labels, t.vis.cites = dict(self._nums[0]), dict(self._nums[1])
            if t.mode != "source":
                t.vis.restyle()

    def _load_result(self) -> None:
        """The PDF of an earlier session."""
        p = self.project
        self.sync = None
        self._numbers()
        if p and p.main and p.pdf and p.pdf.is_file():
            self.pdf.view.load(p.pdf)
            pdf, base = p.pdf, p.main.parent
            jobs.start(lambda j: SyncTeX.load(pdf.with_suffix(".synctex"), base), lambda s: setattr(self, "sync", s) if self.project is p else None)
        else:
            self.pdf.view.load(None)

    def stop_build(self) -> None:
        self._again = False
        if self.job and self.job.running:
            self.job.cancel()
            self.st_msg.setText("Stopping")

    def set_auto(self, on: bool) -> None:
        self.settings.set("build.auto", on)
        if on:
            self.build(quiet=True)

    def _auto_build(self) -> None:
        if self.settings.get("build.auto") and self.project and self.project.main and self.dist and not any(d.severity == Severity.ERROR for d in self.lint_ds):
            self.build(quiet=True)

    def set_engine(self, e: str) -> None:
        if self.project:
            self.project.config.engine = e
            self.project.config.save(self.project.root)

    def set_bibtool(self, e: str) -> None:
        if self.project:
            self.project.config.bib = e
            self.project.config.save(self.project.root)

    def clean(self) -> None:
        p = self.project
        if p and p.main and p.build_dir.is_dir():
            self.stop_build()
            self.pdf.view.load(None)
            shutil.rmtree(p.build_dir, ignore_errors=True)
            self.sync = None
            self.build_ds = []
            self._show_problems()
            self.say("The build files are removed.")

    def next_error(self) -> None:
        ds = [d for d in self.problems.ds if d.severity == Severity.ERROR and d.line] or [d for d in self.problems.ds if d.severity == Severity.WARNING and d.line]
        if not ds:
            return self.say("No problems.")
        self._err = (getattr(self, "_err", -1) + 1) % len(ds)
        d = ds[self._err]
        self.goto_line(d.file, d.line, d.data.get("pos", -1))
        self.say(d.message + (f" {d.hint}" if d.hint else ""), d.severity.value)
        return None

    def sync_forward(self) -> None:
        t = self.tab()
        if not t or not self.project:
            return
        if not self.sync:
            return self.say("Build the project first.")
        line = t.buf.doc.findBlock(t.selection()[1]).blockNumber() + 1
        hits = self.sync.forward(t.path, line)
        if not hits:
            return self.say("This line has no place in the PDF.")
        pg = hits[0].page
        self.show_dock("pdf")
        self.pdf.view.show_boxes(pg - 1, [QRectF(h.x, h.y, h.w, h.h) for h in hits if h.page == pg])
        return None

    def sync_inverse(self, page: int, x: float, y: float) -> None:
        if self.sync and (r := self.sync.inverse(page + 1, x, y)):
            f, line = r
            if t := self.open_file(f):
                t.goto(t.buf.doc.findBlockByNumber(line - 1).position())

    def open_pdf(self) -> None:
        if self.project and self.project.pdf and self.project.pdf.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.pdf)))
        else:
            self.say("Build the project first.")

    def save_pdf(self) -> None:
        p = self.project
        if not p or not p.pdf or not p.pdf.is_file():
            return self.say("Build the project first.")
        f, _ = QFileDialog.getSaveFileName(self, "Save PDF", str(p.root.parent / f"{p.root.name}.pdf"), "PDF (*.pdf)")
        if f:
            shutil.copy2(p.pdf, f)
        return None

    def build_settings(self) -> None:
        if not self.need_project():
            return
        p, c = self.project, self.project.config
        ms = [p.rel(m) for m in p.mains()] or [""]
        ck = {k: QCheckBox(t) for k, t in (("latexmk", "Let latexmk run the build"), ("trust", "I trust this project"), ("shell", "Allow \\write18 (shell escape)"))}
        for k, v in (("latexmk", c.use_latexmk), ("trust", c.trusted), ("shell", c.shell_escape)):
            ck[k].setChecked(v)
        ck["shell"].setEnabled(c.trusted)
        ck["trust"].toggled.connect(lambda on: (ck["shell"].setEnabled(on), on or ck["shell"].setChecked(False)))
        d = Form(self, "Build settings of this project", {
            "main": ("Main file", combo(ms, p.rel(p.main) if p.main else "")), "engine": ("Engine", combo([("Automatic", "auto"), ("pdfLaTeX", "pdflatex"), ("XeLaTeX", "xelatex"), ("LuaLaTeX", "lualatex")], c.engine)),
            "bib": ("Bibliography", combo([("Automatic", "auto"), ("BibTeX", "bibtex"), ("Biber", "biber"), ("None", "none")], c.bib)), "latexmk": ("", ck["latexmk"]), "args": ("More TeX options", QLineEdit(" ".join(c.extra_args))), "trust": ("", ck["trust"]), "shell": ("", ck["shell"])},
            "TeX can read and write files. A project that is not trusted runs with restricted file access. Shell escape lets a document start any program on this computer; packages such as minted need it. Allow it only for sources you know.")
        if d.exec():
            c.engine, c.bib, c.use_latexmk, c.trusted = d.get("engine"), d.get("bib"), d.get("latexmk"), d.get("trust")
            c.shell_escape = c.trusted and d.get("shell")
            c.extra_args = d.get("args").split()
            c.save(p.root)
            if d.get("main") and p.root / d.get("main") != p.main:
                self.set_main(p.root / d.get("main"))
            self.engine.setCurrentIndex(max(0, self.engine.findData(c.engine)))
            self.bibtool.setCurrentIndex(max(0, self.bibtool.findData(c.bib)))

    # ===== review =====
    def add_comment(self) -> None:
        t = self.tab()
        if not t or not self.need_project() or not t.buf.project:
            return
        a, b = t.selection()
        if a == b:
            c = t.buf.doc.findBlock(a)
            w = re.search(r"\S*$", c.text()[: a - c.position()])
            a -= len(w[0]) if w else 0
            m = re.match(r"\S+", t.text()[a:])
            b = a + (m.end() if m else 0)
        s, ok = QInputDialog.getMultiLineText(self, "Comment", f"Comment on \"{' '.join(t.text()[a:b].split())[:80]}\":")
        if ok and s.strip():
            self.review.add(self.project.rel(t.path), t.text(), a, b, s.strip(), self.settings.get("author"))
            self.marks()
            self.show_dock("review")
            self.review_panel.refresh()

    def next_mark(self, d: int) -> None:
        t = self.tab()
        ms = sorted(m[:2] for m in t.code.marks) if t else []
        if not ms:
            return self.say("This file has no comments or tracked changes.")
        p = t.selection()[0]
        nxt = [m for m in ms if m[0] > p] if d > 0 else [m for m in ms if m[0] < p]
        m = (nxt[0] if d > 0 else nxt[-1]) if nxt else (ms[0] if d > 0 else ms[-1])
        return t.goto(*m)

    def marked_pdf(self) -> None:
        """Build a copy in which tracked changes are printed with the changes package."""
        p, r = self.project, self.review
        if not p or not p.main or not r or not r.tracking:
            return self.say("Turn on Track changes first. The PDF shows what changed since then.")
        if not self.dist:
            return self.say("No LaTeX installation was found.", "warning")
        self.save_all()
        out = p.root / META / "marked"
        shutil.rmtree(out, ignore_errors=True)
        for f in p.files():
            q = out / f.relative_to(p.root)
            q.parent.mkdir(parents=True, exist_ok=True)
            if f in p.tex_files():
                s = r.marked(p.rel(f), p.text(f))
                if f == p.main:
                    from ..latex.edits import apply
                    from ..latex.parser import parse

                    s = apply(s, F.ensure_package(parse(s), "changes"))
                write_text(q, s)
            else:
                shutil.copy2(f, q)
        dist, s = self.dist, self.settings
        dest = p.root / f"{p.main.stem}-changes.pdf"
        self.say("Building the marked PDF...")

        def work(j):
            res = Builder(Project(out, out / p.rel(p.main)), dist, timeout=s.get("build.timeout"), on_missing=self._on_missing(dist, lambda x: None), token=j.token).build(True)
            if not res.ok:
                raise RuntimeError("The marked version does not compile: " + (res.errors[0].message if res.errors else "see the log"))
            shutil.copy2(res.pdf, dest)
            return dest

        jobs.start(work, lambda d: (self.explorer.refresh(), self.say(f"{d.name} is in the project folder.", "info", [("Open", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(d))))])), lambda m, _: self.say(m, "error"))
        return None

    def compare_files(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(self, "Choose two files", str(self.project.root if self.project else Path.home()), "Text (*.tex *.bib *.sty *.cls *.txt);;All files (*)")
        if len(fs) == 1 and self.tab():
            fs = [str(self.path()), *fs]
        if len(fs) == 2:
            CompareDialog(self, read_text(Path(fs[0])), read_text(Path(fs[1])), (Path(fs[0]).name, Path(fs[1]).name)).show()
        elif fs:
            self.say("Choose two files, or one to compare with the open file.")

    def word_count(self) -> None:
        p, t = self.project, self.tab()
        fs = p.tex_files() if p and p.main else [t.path] if t else []
        if not fs:
            return
        n = sum(len(words(self.parsed(f))) for f in fs)
        ab = next((len(words(d, (e.body_start, e.body_end))) for f in fs if (d := self.parsed(f)) and (e := d.env("abstract"))), 0)
        sel = ""
        if t and t.is_tex and (s := t.selection())[0] < s[1]:
            sel = f" Selection: {len(words(self.doc(), s))}."
        self.say(f"{n} words in the document" + (f", {ab} in the abstract" if ab else "") + "." + sel + " Formulas, tables and commands are not counted.")

    # ===== journals =====
    def convert(self, template: str = "") -> None:
        from .convertui import ConvertDialog

        self.save_all()
        dist = self.dist
        d = ConvertDialog(self, self.settings, dist, self.project.root if self.project else None, template if isinstance(template, str) else "", self._on_missing(dist, lambda s: None) if dist else None)
        d.opened.connect(self.open_project)
        d.show()
        self.windows["convert"] = d

    def _open_window(self, k: str, make) -> QWidget:
        w = self.windows.get(k)
        if w is None or not w.isVisible():
            w = self.windows[k] = make()
        w.show()
        w.raise_()
        w.activateWindow()
        return w

    def templates(self) -> None:
        from .managers import Templates

        def make():
            d = Templates(self)
            d.convert.connect(self.convert)
            d.create.connect(self.new_project)
            return d

        self._open_window("templates", make)

    def bibliography(self, keys: list[str] | None = None) -> None:
        from .managers import Bibliography

        if not self.need_project():
            return
        w = self._open_window("bib", lambda: Bibliography(self))
        w.refresh()
        if isinstance(keys, list) and keys:
            for i in range(w.t.rowCount()):
                if w.t.item(i, 0).text() == keys[0].strip():
                    w.t.selectRow(i)

    def packages(self) -> None:
        from .managers import Packages

        self._open_window("packages", lambda: Packages(self))

    def install_tex(self) -> None:
        from .managers import TexSetup

        d = TexSetup(self, self.settings)
        d.exec()
        if d.ok:
            self.find_tex()
            self.say("LaTeX is installed.")

    def find_tex(self) -> None:
        self.dist = tx.detect(self.settings.get("tex.distribution"))
        for i in range(self.tabs.count()):
            for e in self.tabs.widget(i).views():
                e.find = self.dist.find if self.dist else None
        self._refresh_all()

    def install_files(self, files: list[str]) -> None:
        if not self.dist:
            return self.say("No LaTeX installation was found.", "warning", [("Install LaTeX...", self.install_tex)])
        d = self.dist
        self.log.t.clear()
        self.st_bar.show()
        j = jobs.Job("Installing")
        j.text.connect(self.log.t.appendPlainText)
        j.ended.connect(self.st_bar.hide)
        jobs.start(lambda j: self._on_missing(d, j.text.emit)(files), lambda got: (d.invalidate(), self.recheck(), self.say(f"Installed: {', '.join(got)}." if got else "Nothing was installed.")), lambda m, _: self.say(m, "error"), job=j)
        return None

    def check_journal(self) -> None:
        from ..compliance.checker import Limits, check
        from ..templates.library import Library

        p = self.project
        if not p or not p.main:
            return self.say("Open a project first.")
        self.save_all()
        tpl, sample = None, ""
        if p.config.journal:
            try:
                tpl, sample = Library().directory(p.config.journal)
            except ValueError:
                pass
        root, main, last, dist = p.root, p.main, self.last, self.dist
        lim = Limits(**p.config.limits)
        self.show_dock("journal")
        self.journal.sum.setText("Checking...")

        def done(c) -> None:
            self.compliance = c
            self.journal.show_list(c.findings)
            self.journal.sum.setText(", ".join(f"{k}: {v}" for k, v in c.stats.items()) + ("" if last else ". Build first for page and width checks."))

        jobs.start(lambda j: check(Project(root, main), dist.find if dist else lambda n: None, last, tpl, sample, lim), done, lambda m, _: self.say(m, "error"))
        return None

    def export_check(self) -> None:
        from ..compliance.checker import report_html

        if not self.compliance:
            return self.say("Run the check first.")
        f, _ = QFileDialog.getSaveFileName(self, "Export report", str(self.project.root / "journal-check.html"), "HTML (*.html)")
        if f:
            write_text(Path(f), report_html(self.compliance, self.project.root.name))
            self.say(f"Saved {f}.", "info", [("Open", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(f)))])
        return None

    def journal_settings(self) -> None:
        from ..templates.catalog import BY_ID, CATALOG
        from ..templates.library import Library

        if not self.need_project():
            return
        p = self.project
        items = [("Only general checks", "")] + [(e.name, e.id) for e in CATALOG] + [(s.name, s.id) for s in Library().stored() if s.id not in BY_ID]

        def sp(k: str) -> QSpinBox:
            x = QSpinBox()
            x.setRange(0, 100000)
            x.setSpecialValueText("No limit")
            x.setValue(p.config.limits.get(k, 0))
            return x

        d = Form(self, "Journal and limits", {"j": ("Journal", combo(items, p.config.journal)), "max_pages": ("Pages at most", sp("max_pages")), "max_words": ("Words at most", sp("max_words")), "max_abstract": ("Words in the abstract at most", sp("max_abstract"))}, "Take the limits from your journal's guide for authors.")
        if d.exec():
            p.config.journal = d.get("j")
            p.config.limits = {k: d.get(k) for k in ("max_pages", "max_words", "max_abstract") if d.get(k)}
            p.config.save(p.root)
            self.check_journal()

    def check_tables(self) -> None:
        """Widths of all tables, measured in the last build where possible."""
        from ..figures.images import WIDTHS
        from ..tables import model as T

        p = self.project
        if not p or not p.main:
            return
        full, col = WIDTHS.get(self.cls(), (345, 345))
        ds = []
        for f in p.tex_files():
            d = p.parsed(f)[0]
            for e in d.envs("table", "table*"):
                try:
                    t = T.from_latex(e.src)
                except (ValueError, IndexError):
                    continue
                have = full if e.name.endswith("*") else col
                need = T.estimate_width(t)
                ad = T.advise(t, col, full, cls=self.cls())
                if ad:
                    ds.append(Diagnostic(Severity.WARNING, f"The table {t.label or ''} needs about {need:.0f} pt, the {'page' if e.name.endswith('*') else 'column'} has {have:.0f} pt", p.rel(f), d.line_of(e.start), "width", "lint", "Open the table editor (F4). " + "; ".join(a.text for a in ad), {"pos": e.start}))
        self._found(ds + [d for d in self.build_ds if d.code == "overfull"], "All tables fit.")

    def _found(self, ds: list[Diagnostic], none: str) -> None:
        if not ds:
            return self.say(none)
        self.problems.show_list(ds)
        self.show_dock("problems")
        return self.say(f"{len(ds)} found. The list below shows them until you change the text.")

    def check_images(self) -> None:
        from ..compliance.checker import Checker

        p = self.project
        if not p or not p.main:
            return
        c = Checker(p, self.dist.find if self.dist else lambda n: None)
        c._images()
        self._found(c.r.findings, "All images are fine.")

    def unused_images(self) -> None:
        if not self.need_project():
            return
        fs = self.project.unused_images()
        if not fs:
            return self.say("Every image is used.")
        d = Picker(self, "Unused images", [(str(f), self.project.rel(f), f"{f.stat().st_size / 1024:.0f} KB") for f in fs], True, ok="Move to Recycle Bin")
        if d.exec() and d.values() and ask(self, "Unused images", f"Move {len(d.values())} images to the Recycle Bin?", "Move"):
            from PySide6.QtCore import QFile

            bad = [f for f in d.values() if not QFile.moveToTrash(f)]
            self.project_changed()
            if bad:
                self.say(f"{len(bad)} images could not be moved.", "warning")
        return None

    def convert_svg(self) -> None:
        from ..figures.images import svg_to_pdf

        fs, _ = QFileDialog.getOpenFileNames(self, "SVG images", str(self.project.root if self.project else ""), "SVG (*.svg)")
        done = []
        for f in fs:
            q = Path(f).with_suffix(".pdf")
            if q.exists() and not ask(self, "Convert", f"{q.name} exists. Replace it?", "Replace"):
                continue
            try:
                svg_to_pdf(Path(f), q)
                done.append(q.name)
            except Exception as e:
                self.say(f"{Path(f).name}: {e}", "error")
        if done:
            self.project_changed()
            self.say(f"Made {', '.join(done)}.")

    # ===== view =====
    def mode(self, m: str) -> None:
        t = self.tab()
        if t:
            t.set_mode(m)
            self._numbers_to(t)
            self.cmd[t.mode].setChecked(True)

    def split(self, on: bool) -> None:
        if t := self.tab():
            t.set_split(on)

    def zoom(self, d: int) -> None:
        t = self.tab()
        if not t:
            return
        if t.active is t.vis:
            t.vis.zoom(d)
        else:
            self.settings.set("editor.font_size", max(6, min(36, self.settings.get("editor.font_size") + d)))
            for e in t.views():
                e.apply_settings()

    def show_dock(self, k: str) -> None:
        d = self.docks[k]
        d.show()
        d.raise_()
        self._shown(k)

    def full(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    _focus: QByteArray | None = None

    def focus_mode(self) -> None:
        """Only the text."""
        if self._focus is None:
            self._focus = self.saveState()
            self._was_full = self.isFullScreen()
            for d in self.docks.values():
                d.hide()
            self.ribbon.hide()
            self.statusBar().hide()
            self.tabs.tabBar().hide()
            self.showFullScreen()
        else:
            self.ribbon.show()
            self.statusBar().show()
            self.tabs.tabBar().show()
            if not self._was_full:
                self.showNormal()
            self.restoreState(self._focus)
            self._focus = None

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape and self._focus is not None:
            self.focus_mode()
        else:
            super().keyPressEvent(e)

    BUILTIN = {"Writing": ("explorer", "outline", "pdf", "problems", "journal", "log", "search"), "Text and PDF": ("pdf",), "Text only": (), "Reviewing": ("outline", "pdf", "review", "history"), "Submitting": ("explorer", "pdf", "journal", "problems")}

    def fill_workspaces(self) -> None:
        m = self.ws_menu
        m.clear()
        for n in self.BUILTIN:
            m.addAction(n, lambda n=n: self.workspace(n))
        own = self.settings.get("layouts")
        if own:
            m.addSeparator()
        for n in own:
            m.addAction(n, lambda n=n: self.workspace(n))
        m.addSeparator()
        m.addAction("Save this layout...", self._save_workspace)
        if own:
            m.addAction("Delete a layout...", self._del_workspace)

    def workspace(self, n: str) -> None:
        own = self.settings.get("layouts")
        if n in own:
            self.restoreState(QByteArray(base64.b64decode(own[n])))
            return
        self._default_layout(self.BUILTIN[n])
        if n == "Reviewing":
            self.docks["review"].raise_()
        if n == "Submitting":
            self.docks["journal"].raise_()

    def _save_workspace(self) -> None:
        n, ok = QInputDialog.getText(self, "Save layout", "Name:")
        if ok and n.strip() and n.strip() not in self.BUILTIN:
            self.settings.set("layouts", self.settings.get("layouts") | {n.strip(): base64.b64encode(self.saveState().data()).decode()})

    def _del_workspace(self) -> None:
        own = self.settings.get("layouts")
        n, ok = QInputDialog.getItem(self, "Delete layout", "Layout:", list(own), 0, False)
        if ok:
            self.settings.set("layouts", {k: v for k, v in own.items() if k != n})

    def _restore_layout(self) -> None:
        d = self.settings.get("layout")
        if d.get("geometry"):
            self.restoreGeometry(QByteArray(base64.b64decode(d["geometry"])))
        if d.get("state"):
            self.restoreState(QByteArray(base64.b64decode(d["state"])))
        self.ribbon.set_pinned(d.get("ribbon", True))
        self._pdf_toggle()

    # ===== program =====
    def settings_dialog(self, page: str = "") -> None:
        from .managers import SettingsDialog

        old = (self.settings.get("theme"), self.settings.get("tex.distribution"))
        if SettingsDialog(self, page if isinstance(page, str) else "").exec():
            if self.settings.get("theme") != old[0]:
                self.set_theme(self.settings.get("theme"))
            else:
                self.apply_settings()
            if self.settings.get("tex.distribution") != old[1]:
                self.find_tex()
            self.ai.refresh()

    def check_update(self, asked: bool = False) -> None:
        from ..update import updates

        def done(r) -> None:
            if r:
                self.say(f"LaTeX Journal Editor {r.version} is available. You have {__version__}.", "info", [("What is new", lambda: self.open_url(r.page)), ("Install", lambda: self._update(r))])
            elif asked:
                self.say(f"You have the newest version ({__version__}).")

        jobs.start(lambda j: updates.check(self.settings.get("updates.feed")), done, lambda m, _: asked and self.say(f"The update server could not be asked: {m}", "warning"))

    def _update(self, r) -> None:
        import sys

        from ..update import updates

        if not getattr(sys, "frozen", False) or paths.is_portable() or not r.installer:
            return self.open_url(r.page)
        j = jobs.Job("Downloading the update")
        j.progress.connect(lambda m, f: self.st_msg.setText(f"{m} {f * 100:.0f} %" if f >= 0 else m))

        def ready(exe: Path) -> None:
            if ask(self, "Update", "The update is downloaded and checked. Close LaTeX Journal Editor and install it?", "Install") and self.close_project():
                updates.start(exe)
                self.close()

        jobs.start(lambda j: updates.download(r, lambda m, f: j.progress.emit(m, f)), ready, lambda m, _: self.say(m, "error"), job=j)
        return None

    def about(self) -> None:
        QMessageBox.about(self, APP_NAME, f"<h3>{APP_NAME} {__version__}</h3><p>LaTeX editor and journal manuscript formatter.</p><p>MIT licence, © 2026 Imad Safi. Uses Qt (LGPL), PDFium (BSD) and, when installed, TeX Live. All licences are in THIRD_PARTY.md.</p><p>{self.dist.name if self.dist else 'No LaTeX installation'}</p>")

    def _startup(self) -> None:
        ps = [x for x in self.recovery.pending() if x[0] not in self.buffers or self.buffers[x[0]].text != x[2]]
        if ps:
            when = time.strftime("%d %b %H:%M", time.localtime(ps[0][1]))
            self.say(f"Unsaved text from {when} was found: {', '.join(p.name for p, _, _ in ps[:5])}.", "warning", [("Recover", lambda: self._recover_files(ps)), ("Compare", lambda: self._compare_recovered(ps)), ("Discard", lambda: [self.recovery.clear(p) for p, _, _ in ps])])
        if self.settings.get("updates.check"):
            self.check_update()

    def _compare_recovered(self, ps) -> None:
        for p, _, s in ps[:5]:
            CompareDialog(self, read_text(p) if p.is_file() else "", s, (f"{p.name}: on disk", f"{p.name}: recovered")).show()
        self._startup()

    def _recover_files(self, ps) -> None:
        from .editor import set_text

        for p, _, s in ps:
            if not p.is_file():
                try:
                    write_text(p, "")
                except OSError as e:
                    self.say(f"{p}: {e}", "error")
                    continue
            if not self.project:
                self.open_project(self._root_of(p), p)
            if t := self.open_file(p):
                set_text(t.buf.doc, s)
        self.say("The text is back in the editor. Save it to keep it.")

    def changeEvent(self, e) -> None:
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.project and self.docks["git"].isVisible():
            QTimer.singleShot(0, self.git.refresh)
        super().changeEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        self.drop_files([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])

    def closeEvent(self, e) -> None:
        if self._focus is not None:
            self.focus_mode()
        d = {"geometry": base64.b64encode(self.saveGeometry().data()).decode(), "state": base64.b64encode(self.saveState().data()).decode(), "ribbon": self.ribbon.pinned}
        if not self.close_project():
            e.ignore()
            return
        self.bridge.closed = True
        self.settings.set("layout", d)
        for t in self.timers.values():
            t.stop()
        for _ in range(50):  # a thread may still wait for an answer from this window
            if jobs.stop_all(100):
                break
            QApplication.processEvents()
        super().closeEvent(e)


__all__ = ["MODES", "Window"]
