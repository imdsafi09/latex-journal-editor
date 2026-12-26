"""The panels around the editor. ``w`` is always the main window."""

from __future__ import annotations

import html
import re
import time
from pathlib import Path

from PySide6.QtCore import QFile, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..ai import assist, providers
from ..build.engine import read_log
from ..core.diagnostics import Diagnostic, Severity
from ..core.fsutil import read_text
from ..latex.edits import Edit
from ..project.git import Git
from ..project.model import BUILD, IMAGE_EXTS, META
from . import jobs, theme
from .compare import TextCompare
from .dialogs import ask, buttons, note, tool

ROLE = Qt.ItemDataRole.UserRole


def tree(headers: list[str] | None = None) -> QTreeWidget:
    t = QTreeWidget()
    t.setObjectName("flat")
    if headers:
        t.setHeaderLabels(headers)
        t.setRootIsDecorated(False)
    else:
        t.setHeaderHidden(True)
    t.setIndentation(14)
    t.setIconSize(QSize(16, 16))
    t.setUniformRowHeights(True)
    return t


class Panel(QWidget):
    def __init__(self, w):
        super().__init__()
        self.w = w
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(0)
        self.bar = QHBoxLayout()
        self.bar.setContentsMargins(6, 3, 6, 3)
        self.bar.setSpacing(8)
        self.v.addLayout(self.bar)


ICONS = {".tex": "mdi6.file-document-outline", ".bib": "mdi6.bookshelf", ".cls": "mdi6.file-cog-outline", ".sty": "mdi6.file-cog-outline", ".bst": "mdi6.file-cog-outline", ".pdf": "mdi6.file-pdf-box", **dict.fromkeys([".png", ".jpg", ".jpeg", ".eps", ".svg"], "mdi6.file-image-outline")}


class Explorer(Panel):
    def __init__(self, w):
        super().__init__(w)
        self.bar.addWidget(tool("New file", "mdi6.file-plus-outline", self.new_file))
        self.bar.addWidget(tool("New folder", "mdi6.folder-plus-outline", self.new_folder))
        self.bar.addWidget(tool("Refresh", "mdi6.refresh", self.refresh))
        self.bar.addStretch(1)
        self.t = tree()
        self.t.setAccessibleName("Project files")
        self.t.itemActivated.connect(lambda i, _: self._open(i))
        self.t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.t.customContextMenuRequested.connect(self._menu)
        self.v.addWidget(self.t, 1)

    def refresh(self) -> None:
        p = self.w.project
        shut = set()

        def walk(i: QTreeWidgetItem) -> None:
            if i.childCount() and not i.isExpanded():
                shut.add(i.data(0, ROLE))
            for k in range(i.childCount()):
                walk(i.child(k))

        for k in range(self.t.topLevelItemCount()):
            walk(self.t.topLevelItem(k))
        self.t.clear()
        if not p:
            return
        dirs: dict[Path, QTreeWidgetItem] = {}

        def folder(d: Path) -> QTreeWidgetItem | None:
            if d == p.root:
                return None
            if d not in dirs:
                i = QTreeWidgetItem([d.name])
                i.setIcon(0, theme.icon("mdi6.folder-outline", "dim"))
                i.setData(0, ROLE, str(d))
                up = folder(d.parent)
                (up.addChild(i) if up else self.t.addTopLevelItem(i))
                dirs[d] = i
            return dirs[d]

        files = p.files()
        for d in sorted({x for x in p.root.rglob("*") if x.is_dir() and not {META, BUILD, ".git", "__pycache__"} & set(x.relative_to(p.root).parts)}):
            folder(d)
        for f in sorted(files, key=lambda x: (x.parent, x.name.lower())):
            i = QTreeWidgetItem([f.name])
            i.setData(0, ROLE, str(f))
            i.setIcon(0, theme.icon(ICONS.get(f.suffix.lower(), "mdi6.file-outline"), "accent" if f == p.main else "dim"))
            i.setToolTip(0, p.rel(f) + (" (main file)" if f == p.main else ""))
            if f == p.main:
                ft = i.font(0)
                ft.setBold(True)
                i.setFont(0, ft)
            up = folder(f.parent)
            (up.addChild(i) if up else self.t.addTopLevelItem(i))
        for i in dirs.values():
            i.setExpanded(i.data(0, ROLE) not in shut)

    def _open(self, i: QTreeWidgetItem) -> None:
        f = Path(i.data(0, ROLE))
        if f.is_file():
            self.w.open_file(f)

    def _here(self) -> Path:
        i = self.t.currentItem()
        p = Path(i.data(0, ROLE)) if i else self.w.project.root
        return p if p.is_dir() else p.parent

    def new_file(self) -> None:
        if not self.w.need_project():
            return
        n, ok = QInputDialog.getText(self, "New file", "Name:", text="section.tex")
        if ok and n.strip():
            f = self._target(n)
            if f:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("", "utf-8")
                self.refresh()
                self.w.open_file(f)

    def _target(self, n: str) -> Path | None:
        f = (self._here() / n.strip()).resolve()
        if not f.is_relative_to(self.w.project.root) or f.exists() or re.search(r'[<>:"|?*]', n.strip()):
            QMessageBox.information(self, "New file", f"{n} already exists or is not a valid name inside the project.")
            return None
        return f

    def new_folder(self) -> None:
        if not self.w.need_project():
            return
        n, ok = QInputDialog.getText(self, "New folder", "Name:")
        if ok and n.strip() and (f := self._target(n)):
            f.mkdir(parents=True)
            self.refresh()

    def _menu(self, q) -> None:
        i = self.t.itemAt(q)
        m = QMenu(self)
        if i:
            f = Path(i.data(0, ROLE))
            if f.is_file():
                m.addAction("Open", lambda: self.w.open_file(f))
                if f.suffix.lower() == ".tex":
                    m.addAction("Use as main file", lambda: self.w.set_main(f))
                    m.addAction("Insert \\input here", lambda: self.w.insert_input(f))
                if f.suffix.lower() in IMAGE_EXTS:
                    m.addAction("Insert as figure...", lambda: self.w.figure_dialog([f]))
            m.addAction("Rename...", lambda: self._rename(f))
            m.addAction("Move to Recycle Bin", lambda: self._trash(f))
            m.addSeparator()
        m.addAction("New file...", self.new_file)
        m.addAction("New folder...", self.new_folder)
        if self.w.project:
            m.addAction("Show in File Explorer", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._here()))))
        m.exec(self.t.viewport().mapToGlobal(q))

    def _rename(self, f: Path) -> None:
        n, ok = QInputDialog.getText(self, "Rename", "New name:", text=f.name)
        if not ok or not n.strip() or n == f.name:
            return
        g = f.with_name(n.strip())
        if g.exists() and g != f or re.search(r'[<>:"|?*\\/]', n):
            QMessageBox.information(self, "Rename", f"{n} already exists or is not a valid name.")
            return
        old = self.w.project.rel(f)
        try:
            self.w.close_paths(f)
            f.rename(g)
        except OSError as e:
            QMessageBox.warning(self, "Rename", str(e))
            return
        self.w.renamed(old, self.w.project.rel(g))
        self.refresh()

    def _trash(self, f: Path) -> None:
        if ask(self, "Delete", f"Move {f.name} to the Recycle Bin?", "Move to Recycle Bin"):
            self.w.close_paths(f)
            if not QFile.moveToTrash(str(f)):
                QMessageBox.warning(self, "Delete", f"{f.name} could not be moved to the Recycle Bin. It was not deleted.")
            self.w.project_changed()


class Outline(Panel):
    IC = {"section": "mdi6.format-header-pound", "figure": "mdi6.image-outline", "table": "mdi6.table", "equation": "mdi6.function-variant", "algorithm": "mdi6.code-braces"}

    def __init__(self, w):
        super().__init__(w)
        self.floats = QCheckBox("Figures, tables, equations")
        self.floats.setChecked(True)
        self.floats.toggled.connect(lambda _: self.refresh())
        self.bar.addWidget(self.floats)
        self.bar.addStretch(1)
        self.t = tree()
        self.t.setAccessibleName("Document outline")
        self.t.itemClicked.connect(lambda i, _: self.w.goto(*i.data(0, ROLE)))
        self.t.itemActivated.connect(lambda i, _: self.w.goto(*i.data(0, ROLE)))
        self.v.addWidget(self.t, 1)

    def refresh(self) -> None:
        """All files of the document in reading order."""
        self.t.clear()
        p = self.w.project
        if not p:
            return
        cur = self.w.path()
        files = p.tex_files() if p.main else []
        if cur and cur not in files and cur.suffix.lower() == ".tex":
            files = [cur]
        seen: set[Path] = set()
        flat: list[tuple[int, object, Path]] = []  # (level, item, file); floats have level 99

        def read(f: Path) -> None:
            """Sections of a file, with the files it inputs at the place where it inputs them."""
            if f in seen:
                return
            seen.add(f)
            try:
                _, fx = p.parsed(f)
            except OSError:
                return
            here: list[tuple[int, object]] = [(pos, p.resolve_tex(n, f.parent)) for n, pos in fx.inputs]

            def walk(xs) -> None:
                for x in xs:
                    here.append((x.start, x))
                    walk(x.children)

            walk(fx.outline)
            for _, x in sorted(here, key=lambda h: h[0]):
                if isinstance(x, Path):
                    read(x)
                elif x is not None:
                    flat.append((x.level if x.kind == "section" else 99, x, f))

        for f in files:
            read(f)
        stack: list[tuple[int, QTreeWidgetItem]] = []
        for lv, x, f in flat:
            k = x.kind.rstrip("*")
            if k != "section" and not self.floats.isChecked():
                continue
            while stack and stack[-1][0] >= lv:
                stack.pop()
            i = QTreeWidgetItem([(x.title or x.label or k).strip()[:120] or k])
            i.setIcon(0, theme.icon(self.IC.get(k, "mdi6.circle-small"), "dim"))
            i.setData(0, ROLE, (str(f), x.start))
            i.setToolTip(0, i.text(0) + (f"\n{x.label}" if x.label else "") + (f"\n{p.rel(f)}" if len(files) > 1 else ""))
            stack[-1][1].addChild(i) if stack else self.t.addTopLevelItem(i)
            stack.append((lv, i))
        self.t.expandAll()


SEV = {Severity.ERROR: ("mdi6.close-circle", "error"), Severity.WARNING: ("mdi6.alert", "warning"), Severity.INFO: ("mdi6.information", "info")}


class Problems(Panel):
    """Messages from the build, from the checks while typing and from the journal check."""

    def __init__(self, w, journal: bool = False):
        super().__init__(w)
        self.journal = journal
        self.ds: list[Diagnostic] = []
        self.on = {}
        for s, n in ((Severity.ERROR, "Errors"), (Severity.WARNING, "Warnings"), (Severity.INFO, "Hints")):
            c = QCheckBox(n)
            c.setChecked(True)
            c.toggled.connect(self.fill)
            self.on[s] = c
            self.bar.addWidget(c)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Filter")
        self.find.setMaximumWidth(200)
        self.find.textChanged.connect(self.fill)
        self.bar.addWidget(self.find)
        if journal:
            self.bar.addWidget(tool("Check now", "mdi6.clipboard-check-outline", w.check_journal, "", True))
            self.bar.addWidget(tool("Export report", "mdi6.export", w.export_check, "", True))
        self.bar.addStretch(1)
        self.sum = QLabel()
        self.sum.setObjectName("dim")
        self.bar.addWidget(self.sum)
        self.t = tree(["Message", "What to do", "Place"] + (["Rule"] if journal else []))
        self.t.setWordWrap(True)
        hd = self.t.header()
        hd.setStretchLastSection(False)
        for i in range(self.t.columnCount()):
            hd.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch if i < 2 else QHeaderView.ResizeMode.ResizeToContents)
        self.t.setAccessibleName("Journal check results" if journal else "Problems")
        self.t.itemActivated.connect(self._go)
        self.t.itemClicked.connect(self._go)
        self.t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.t.customContextMenuRequested.connect(self._menu)
        self.v.addWidget(self.t, 1)

    def show_list(self, ds: list[Diagnostic]) -> None:
        self.ds = sorted(ds, key=lambda d: d.severity.rank)
        self.fill()

    def fill(self, *_) -> None:
        from ..compliance.checker import SOURCES

        self.t.clear()
        for s, c in self.on.items():
            c.setText(f"{c.text().split(' (')[0]} ({sum(d.severity == s for d in self.ds)})")
        f = self.find.text().lower()
        for d in self.ds[:3000]:
            if not self.on[d.severity].isChecked() or f and f not in (d.message + d.hint + d.file).lower():
                continue
            i = QTreeWidgetItem([" ".join(d.message.split()), " ".join(d.hint.split()), f"{Path(d.file).name}{':' + str(d.line) if d.line else ''}" if d.file else ""] + ([SOURCES.get(d.data.get('origin'), '')] if self.journal else []))
            i.setIcon(0, theme.icon(*SEV[d.severity]))
            i.setToolTip(0, d.message)
            i.setToolTip(1, d.hint + (f"\n{d.data['url']}" if d.data.get("url") else ""))
            i.setData(0, ROLE, d)
            self.t.addTopLevelItem(i)

    def _go(self, i: QTreeWidgetItem, *_) -> None:
        d: Diagnostic = i.data(0, ROLE)
        if d.file and d.line:
            self.w.goto_line(d.file, d.line, d.data.get("pos", -1))
        elif d.file:
            self.w.open_rel(d.file)

    def _menu(self, q) -> None:
        i = self.t.itemAt(q)
        if not i:
            return
        d: Diagnostic = i.data(0, ROLE)
        m = QMenu(self)
        m.addAction("Copy message", lambda: self.w.clip(f"{d.file}:{d.line}: {d.message}"))
        if d.data.get("url"):
            m.addAction("Open the rule on the publisher's page", lambda: QDesktopServices.openUrl(QUrl(d.data["url"])))
        if d.data.get("package"):
            m.addAction(f"Install {d.data['package']}", lambda: self.w.install_files([d.data["package"] + ".sty"]))
        if fix := self.w.quick_fix(d):
            m.addAction(fix[0], fix[1])
        m.addAction("Explain with the AI assistant", lambda: self.w.ai.explain(d))
        m.exec(self.t.viewport().mapToGlobal(q))


class Log(Panel):
    def __init__(self, w):
        super().__init__(w)
        self.bar.addWidget(tool("Full log file", "mdi6.text-box-outline", self.full, "Show the complete log of the last build", True))
        self.bar.addWidget(tool("Clear", "mdi6.broom", lambda: self.t.clear(), "", True))
        self.bar.addStretch(1)
        self.t = QPlainTextEdit()
        self.t.setObjectName("flat")
        self.t.setReadOnly(True)
        self.t.setMaximumBlockCount(20000)
        self.t.setFont(theme.mono(9.5))
        self.t.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.t.setAccessibleName("Build log")
        self.t.mouseDoubleClickEvent = self._jump
        self.v.addWidget(self.t, 1)

    def full(self) -> None:
        if self.w.project and (s := read_log(self.w.project)):
            self.t.setPlainText(s)

    def _jump(self, e) -> None:
        s = self.t.cursorForPosition(e.position().toPoint()).block().text()
        if m := re.match(r"(?:\./)?([^:*?\"<>|]+\.\w+):(\d+):", s):
            self.w.goto_line(m[1], int(m[2]))


class Search(Panel):
    def __init__(self, w):
        super().__init__(w)
        self.what, self.repl = QLineEdit(), QLineEdit()
        self.what.setPlaceholderText("Find in all files")
        self.repl.setPlaceholderText("Replace with")
        self.case, self.rx = QCheckBox("Match case"), QCheckBox("Regular expression")
        b, r = QPushButton("Find"), QPushButton("Replace in checked")
        for x in (self.what, self.repl):
            self.bar.addWidget(x, 1)
        for x in (self.case, self.rx, b, r):
            self.bar.addWidget(x)
        self.info = QLabel()
        self.info.setObjectName("dim")
        self.bar.addWidget(self.info)
        b.clicked.connect(self.search)
        r.clicked.connect(self.replace)
        self.what.returnPressed.connect(self.search)
        self.t = tree()
        self.t.itemActivated.connect(lambda i, _: i.data(0, ROLE) and self.w.goto(*i.data(0, ROLE)[:2], i.data(0, ROLE)[2]))
        self.t.itemClicked.connect(lambda i, _: i.data(0, ROLE) and self.w.goto(*i.data(0, ROLE)[:2], i.data(0, ROLE)[2]))
        self.v.addWidget(self.t, 1)

    def _pat(self) -> re.Pattern | None:
        s = self.what.text()
        try:
            return re.compile(s if self.rx.isChecked() else re.escape(s), re.M | (0 if self.case.isChecked() else re.I)) if s else None
        except re.error as e:
            self.info.setText(f"Pattern error: {e}")
            return None

    def search(self) -> None:
        from ..project.model import TEXT_EXTS

        self.t.clear()
        p, rx = self.w.project, self._pat()
        if not p or not rx:
            return
        n = 0
        for f in p.files():
            if f.suffix.lower() not in TEXT_EXTS or f.stat().st_size > 5 << 20:
                continue
            t = p.text(f)
            hits = [m for m in rx.finditer(t) if m.end() > m.start()][:2000]
            if not hits:
                continue
            up = QTreeWidgetItem([f"{p.rel(f)}  ({len(hits)})"])
            up.setIcon(0, theme.icon(ICONS.get(f.suffix.lower(), "mdi6.file-outline"), "dim"))
            up.setFlags(up.flags() | Qt.ItemFlag.ItemIsAutoTristate)
            self.t.addTopLevelItem(up)
            for m in hits:
                a = t.rfind("\n", 0, m.start()) + 1
                b = t.find("\n", m.end())
                i = QTreeWidgetItem([f"{t.count(chr(10), 0, a) + 1}:  {t[a : b if b >= 0 else None].strip()[:200]}"])
                i.setCheckState(0, Qt.CheckState.Checked)
                i.setData(0, ROLE, (str(f), m.start(), m.end()))
                up.addChild(i)
            up.setExpanded(True)
            n += len(hits)
        self.info.setText(f"{n} found")

    def replace(self) -> None:
        p, rx = self.w.project, self._pat()
        if not p or not rx:
            return
        todo: dict[Path, list[tuple[int, int]]] = {}
        for k in range(self.t.topLevelItemCount()):
            up = self.t.topLevelItem(k)
            for j in range(up.childCount()):
                if up.child(j).checkState(0) == Qt.CheckState.Checked:
                    f, a, b = up.child(j).data(0, ROLE)
                    todo.setdefault(Path(f), []).append((a, b))
        n = sum(map(len, todo.values()))
        if not n or not ask(self, "Replace in files", f"Replace {n} places in {len(todo)} files?", "Replace", detail="A snapshot is saved first, so you can go back."):
            return
        self.w.snapshot("Before replacing in files")
        done = 0
        for f, spans in todo.items():
            t = p.text(f)
            es = []
            for m in rx.finditer(t):
                if m.span() in spans:
                    try:
                        es.append(Edit(m.start(), m.end(), m.expand(self.repl.text()) if self.rx.isChecked() else self.repl.text()))
                    except (re.error, IndexError) as e:
                        self.info.setText(f"Replacement error: {e}")
                        return
            self.w.edit_file(f, es)
            done += len(es)
        self.search()
        self.info.setText(f"{done} replaced")


class CompareDialog(QDialog):
    def __init__(self, w, a: str, b: str, titles: tuple[str, str], title: str = "Compare"):
        super().__init__(w, Qt.WindowType.Window)
        self.setWindowTitle(title)
        self.resize(1200, 760)
        v = QVBoxLayout(self)
        self.c = TextCompare(w.settings)
        self.c.show_texts(a, b, titles)
        v.addWidget(self.c)


class HistoryPanel(Panel):
    def __init__(self, w):
        super().__init__(w)
        self.bar.addWidget(tool("Save version", "mdi6.camera-outline", self.take, "Save a named version of the project", True))
        self.bar.addStretch(1)
        self.t = tree(["Version", "Time"])
        self.t.setColumnWidth(0, 190)
        self.f = tree(["Changed since then", ""])
        self.f.setColumnWidth(0, 230)
        sp = QSplitter(Qt.Orientation.Vertical)
        sp.addWidget(self.t)
        sp.addWidget(self.f)
        self.v.addWidget(sp, 1)
        h = QHBoxLayout()
        h.setContentsMargins(6, 4, 6, 6)
        self.v.addLayout(h)
        self.b = [QPushButton(x) for x in ("Compare", "Restore file", "Restore all")]
        for x, f in zip(self.b, (self.compare, self.restore_file, self.restore), strict=True):
            x.clicked.connect(f)
            h.addWidget(x)
        self.t.itemSelectionChanged.connect(self._files)
        self.f.itemActivated.connect(lambda *_: self.compare())

    def refresh(self) -> None:
        self.t.clear()
        self.f.clear()
        h = self.w.history
        if not h:
            return
        for s in h.list():
            i = QTreeWidgetItem([s.name or {"auto": "Automatic", "build": "Build"}.get(s.kind, s.kind), time.strftime("%d %b %H:%M", time.localtime(s.time))])
            i.setData(0, ROLE, s.id)
            i.setIcon(0, theme.icon("mdi6.bookmark" if s.name else "mdi6.history", "accent" if s.name else "dim"))
            self.t.addTopLevelItem(i)

    def take(self) -> None:
        if not self.w.need_project():
            return
        n, ok = QInputDialog.getText(self, "Save version", "Name of this version:")
        if ok:
            self.w.save_all()
            if self.w.history.take(n.strip() or time.strftime("Version %d %b %H:%M"), "manual") is None:
                self.w.say("Nothing changed since the last version.")
            self.refresh()

    def _snap(self) -> int | None:
        i = self.t.currentItem()
        return i.data(0, ROLE) if i else None

    def _files(self) -> None:
        self.f.clear()
        s = self._snap()
        if s is None:
            return
        self.w.save_all()
        for f, what in self.w.history.changes(s):
            i = QTreeWidgetItem([f, what])
            i.setData(0, ROLE, f)
            self.f.addTopLevelItem(i)
        if not self.f.topLevelItemCount():
            self.f.addTopLevelItem(QTreeWidgetItem(["No differences to the project now", ""]))

    def _file(self) -> str | None:
        i = self.f.currentItem() or self.f.topLevelItem(0)
        return i.data(0, ROLE) if i else None

    def compare(self) -> None:
        s, f = self._snap(), self._file()
        if s is None or not f:
            return
        old = self.w.history.read(s, f) or b""
        p = self.w.project.root / f
        if b"\0" in old[:4000] or p.suffix.lower() in IMAGE_EXTS:
            self.w.say(f"{f} is not a text file.")
            return
        d = CompareDialog(self.w, old.decode("utf-8", "replace").replace("\r\n", "\n"), read_text(p) if p.is_file() else "", (f"{f}: {self.t.currentItem().text(0)}, {self.t.currentItem().text(1)}", f"{f}: now"), "Compare versions")
        d.show()

    def restore_file(self) -> None:
        s, f = self._snap(), self._file()
        if s is not None and f and ask(self, "Restore file", f"Restore {f} from this version?", "Restore", detail="The present state is saved as a version first."):
            self.w.snapshot("Before restoring " + f)
            self.w.history.restore_file(s, f)
            self.w.reload_all()
            self.refresh()

    def restore(self) -> None:
        s = self._snap()
        if s is not None and ask(self, "Restore version", "Restore the whole project to this version?", "Restore", detail="The present state is saved as a version first. Files added later stay in the project."):
            self.w.snapshot("Before restoring a version")
            self.w.history.restore(s)
            self.w.reload_all()
            self.refresh()


class ReviewPanel(Panel):
    """Comments and tracked changes."""

    def __init__(self, w):
        super().__init__(w)
        self.bar.addWidget(tool("Comment", "mdi6.comment-plus-outline", w.add_comment, "Comment on the selection", True))
        self.track = QCheckBox("Track changes")
        self.track.toggled.connect(self._track)
        self.bar.addWidget(self.track)
        self.bar.addStretch(1)
        tabs = QTabWidget()
        self.v.addWidget(tabs, 1)
        self.c = QTreeWidget()
        self.c.setObjectName("flat")
        self.c.setHeaderHidden(True)
        self.c.setWordWrap(True)
        self.c.itemClicked.connect(self._go)
        self.c.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.c.customContextMenuRequested.connect(self._menu)
        tabs.addTab(self.c, "Comments")
        x = QWidget()
        v = QVBoxLayout(x)
        v.setContentsMargins(0, 0, 0, 0)
        self.h = QTreeWidget()
        self.h.setObjectName("flat")
        self.h.setHeaderHidden(True)
        self.h.setWordWrap(True)
        self.h.itemClicked.connect(lambda i, _: self.w.goto(str(self.w.path()), i.data(0, ROLE).b0, i.data(0, ROLE).b1) if i.data(0, ROLE) else None)
        v.addWidget(self.h, 1)
        r = QHBoxLayout()
        r.setContentsMargins(6, 4, 6, 6)
        v.addLayout(r)
        for t, f in (("Accept", lambda: self._do(True)), ("Reject", lambda: self._do(False)), ("Accept all", lambda: self._all(True)), ("Reject all", lambda: self._all(False))):
            b = QPushButton(t)
            b.clicked.connect(f)
            r.addWidget(b)
        tabs.addTab(x, "Changes in this file")
        self.tabs = tabs

    def refresh(self) -> None:
        r, p = self.w.review, self.w.project
        self.c.clear()
        self.h.clear()
        self.track.blockSignals(True)
        self.track.setChecked(bool(r and r.tracking))
        self.track.blockSignals(False)
        if not r:
            return
        for c in r.comments:
            f = p.root / c.file
            lost = not f.is_file() or c.locate(p.text(f)) is None
            i = QTreeWidgetItem([f"{c.text}\n{c.author + ', ' if c.author else ''}{time.strftime('%d %b', time.localtime(c.time))}, {c.file}" + (" (text was removed)" if lost else "")])
            i.setIcon(0, theme.icon("mdi6.comment-check-outline" if c.resolved else "mdi6.comment-text-outline", "ok" if c.resolved else "accent2"))
            i.setToolTip(0, c.quote)
            i.setData(0, ROLE, c)
            self.c.addTopLevelItem(i)
            for x in c.replies:
                q = QTreeWidgetItem([f"{x['text']}\n{x.get('author', '')}"])
                q.setData(0, ROLE, c)
                i.addChild(q)
            i.setExpanded(True)
        f = self.w.path()
        if r.tracking and f and f.is_relative_to(p.root):
            for k in r.changes(p.rel(f), p.text(f)):
                s = f"Replaced: {k.old.strip()[:90]}\nwith: {k.new.strip()[:90]}" if k.old and k.new else f"Added: {k.new.strip()[:120] or 'white space'}" if k.new else f"Deleted: {k.old.strip()[:120] or 'white space'}"
                i = QTreeWidgetItem([s])
                i.setIcon(0, theme.icon("mdi6.minus" if not k.new else "mdi6.plus" if not k.old else "mdi6.swap-horizontal", "error" if not k.new else "ok"))
                i.setData(0, ROLE, k)
                self.h.addTopLevelItem(i)

    def _track(self, on: bool) -> None:
        r, p = self.w.review, self.w.project
        if not r:
            self.track.setChecked(False)
            return
        if on:
            r.start({p.rel(f): p.text(f) for f in p.files() if f.suffix.lower() in (".tex", ".bib")})
        elif ask(self, "Track changes", "Stop tracking changes?", "Stop", detail="All changes so far count as accepted."):
            r.stop()
        self.w.marks()
        self.refresh()

    def _go(self, i, *_) -> None:
        c = i.data(0, ROLE)
        f = self.w.project.root / c.file
        if f.is_file() and (s := c.locate(self.w.project.text(f))):
            self.w.goto(str(f), *s)

    def _menu(self, q) -> None:
        i = self.c.itemAt(q)
        if not i:
            return
        c = i.data(0, ROLE)
        r = self.w.review
        m = QMenu(self)

        def save() -> None:
            r.save()
            self.w.marks()
            self.refresh()

        def reply() -> None:
            t, ok = QInputDialog.getMultiLineText(self, "Reply", c.text)
            if ok and t.strip():
                c.replies.append({"text": t.strip(), "author": self.w.settings.get("author", ""), "time": time.time()})
                save()

        def edit() -> None:
            t, ok = QInputDialog.getMultiLineText(self, "Edit comment", "Comment:", c.text)
            if ok and t.strip():
                c.text = t.strip()
                save()

        m.addAction("Reply...", reply)
        m.addAction("Edit...", edit)
        m.addAction("Reopen" if c.resolved else "Mark as resolved", lambda: (setattr(c, "resolved", not c.resolved), save()))
        m.addAction("Delete", lambda: (r.comments.remove(c), save()))
        m.exec(self.c.viewport().mapToGlobal(q))

    def _do(self, yes: bool, k=None) -> None:
        i = self.h.currentItem()
        k = k or (i.data(0, ROLE) if i else None)
        f = self.w.path()
        if not k or not f:
            return
        if yes:
            self.w.review.accept(self.w.project.rel(f), k)
        else:
            self.w.edit_file(f, [self.w.review.reject(k)])
        self.w.marks()
        self.refresh()

    def _all(self, yes: bool) -> None:
        f, r, p = self.w.path(), self.w.review, self.w.project
        if not r or not f or not r.tracking:
            return
        rel = p.rel(f)
        ks = r.changes(rel, p.text(f))
        if yes:
            for _ in range(len(ks)):
                now = r.changes(rel, p.text(f))
                if not now:
                    break
                r.accept(rel, now[0])
        elif ks:
            self.w.edit_file(f, [r.reject(k) for k in ks])
        self.w.marks()
        self.refresh()


class GitPanel(Panel):
    def __init__(self, w):
        super().__init__(w)
        self.head = QLabel()
        self.bar.addWidget(self.head)
        self.bar.addStretch(1)
        self.bar.addWidget(tool("Refresh", "mdi6.refresh", self.refresh))
        self.start = QPushButton("Start using Git for this project")
        self.start.clicked.connect(self._init)
        self.v.addWidget(self.start)
        self.t = tree(["File", "State"])
        self.t.itemActivated.connect(lambda i, _: self._diff(i.data(0, ROLE)))
        self.v.addWidget(self.t, 2)
        self.m = QPlainTextEdit()
        self.m.setPlaceholderText("Describe the changes")
        self.m.setMaximumHeight(64)
        self.v.addWidget(self.m)
        self.b = QPushButton("Commit checked files")
        self.b.clicked.connect(self._commit)
        self.v.addWidget(self.b)
        self.l = tree(["Commit", "Time"])
        self.l.itemActivated.connect(lambda i, _: self._old(i.data(0, ROLE)))
        self.v.addWidget(self.l, 2)

    def refresh(self) -> None:
        p = self.w.project
        self.t.clear()
        self.l.clear()
        g = Git(p.root) if p else None
        ok = bool(g and g.available)
        repo = ok and g.is_repo
        for x in (self.t, self.m, self.b, self.l):
            x.setVisible(bool(repo))
        self.start.setVisible(ok and not repo)
        self.head.setText("" if repo or ok else "Git is not installed." if p else "No project is open.")
        if not repo:
            return
        self.head.setText(f"Branch {g.branch()}")
        for st, f in g.status():
            i = QTreeWidgetItem([f, {"??": "new", "M": "changed", "D": "deleted", "A": "added", "R": "renamed"}.get(st.strip(), st)])
            i.setCheckState(0, Qt.CheckState.Checked)
            i.setData(0, ROLE, f)
            self.t.addTopLevelItem(i)
        for h, when, who, msg in g.log(60):
            i = QTreeWidgetItem([msg, when[:16]])
            i.setToolTip(0, f"{h[:10]} {who}")
            i.setData(0, ROLE, h)
            self.l.addTopLevelItem(i)

    def _init(self) -> None:
        try:
            Git(self.w.project.root).init()
        except RuntimeError as e:
            QMessageBox.warning(self, "Git", str(e))
        self.refresh()

    def _commit(self) -> None:
        fs = [self.t.topLevelItem(k).data(0, ROLE) for k in range(self.t.topLevelItemCount()) if self.t.topLevelItem(k).checkState(0) == Qt.CheckState.Checked]
        if not fs or not self.m.toPlainText().strip():
            self.w.say("Select files and describe the changes first.")
            return
        self.w.save_all()
        try:
            Git(self.w.project.root).commit(self.m.toPlainText().strip(), fs)
            self.m.clear()
        except RuntimeError as e:
            QMessageBox.warning(self, "Git", str(e))
        self.refresh()

    def _diff(self, f: str) -> None:
        g, p = Git(self.w.project.root), self.w.project.root / f
        if p.is_file() and p.suffix.lower() not in IMAGE_EXTS:
            try:
                old = g.show("HEAD", f)
            except RuntimeError:
                old = ""
            CompareDialog(self.w, old.replace("\r\n", "\n"), read_text(p), (f"{f}: last commit", f"{f}: now"), "Git").show()

    def _old(self, h: str) -> None:
        d = QDialog(self.w, Qt.WindowType.Window)
        d.setWindowTitle(h[:10])
        d.resize(900, 640)
        v = QVBoxLayout(d)
        t = QPlainTextEdit()
        t.setReadOnly(True)
        t.setFont(theme.mono(10))
        t.setPlainText(Git(self.w.project.root).diff(f"{h}^!"))
        v.addWidget(t)
        d.show()


class AiPanel(Panel):
    """The optional assistant. Nothing is sent before the user has seen the exact text and agreed."""

    def __init__(self, w):
        super().__init__(w)
        self.who = note("")
        self.bar.addWidget(self.who, 1)
        self.bar.addWidget(tool("Assistant settings", "mdi6.cog-outline", lambda: w.settings_dialog("Assistant")))
        x = QWidget()
        v = QVBoxLayout(x)
        v.setContentsMargins(8, 4, 8, 8)
        self.v.addWidget(x, 1)
        self.task = QComboBox()
        for t in assist.TASKS:
            self.task.addItem(t.title, t.id)
        v.addWidget(self.task)
        self.extra = QPlainTextEdit()
        self.extra.setPlaceholderText("Your wishes or question (optional)")
        self.extra.setMaximumHeight(80)
        v.addWidget(self.extra)
        h = QHBoxLayout()
        self.go = QPushButton("Prepare request")
        self.go.setObjectName("primary")
        self.go.clicked.connect(lambda: self.prepare())
        self.stop = QPushButton("Stop")
        self.stop.setEnabled(False)
        self.stop.clicked.connect(lambda: self.job and self.job.cancel())
        h.addWidget(self.go)
        h.addWidget(self.stop)
        h.addStretch(1)
        v.addLayout(h)
        self.out = QTextBrowser()
        self.out.setAccessibleName("Answer of the assistant")
        v.addWidget(self.out, 1)
        self.acts = QWidget()
        a = QHBoxLayout(self.acts)
        a.setContentsMargins(0, 0, 0, 0)
        for t, f in (("Apply the change", self._apply), ("Compare side by side", self._compare), ("Discard", self._drop)):
            b = QPushButton(t)
            b.clicked.connect(f)
            a.addWidget(b)
        a.addStretch(1)
        v.addWidget(self.acts)
        self.acts.hide()
        self.job: jobs.Job | None = None
        self.prop: assist.Proposal | None = None
        self.place: tuple[Path, int, int, str] | None = None

    def refresh(self) -> None:
        p = providers.from_settings(self.w.settings)
        self.who.setText(f"Requests go to {p.destination}." if p else "The assistant is off. Everything else works without it.")
        self.go.setEnabled(p is not None)

    def explain(self, d: Diagnostic) -> None:
        self.w.show_dock("ai")
        self.task.setCurrentIndex(self.task.findData("explain"))
        ctx = ""
        f = self.w.find_rel(d.file) if d.file else None
        if f and d.line:
            ls = self.w.project.text(f).split("\n")
            ctx = "\n".join(ls[max(0, d.line - 6) : d.line + 5])
        self.prepare(f"{d.message}\n{d.file}:{d.line}" if d.file else d.message, ctx)

    def prepare(self, source: str = "", context: str = "") -> None:
        prov = providers.from_settings(self.w.settings)
        if not prov:
            return self.refresh()
        t = assist.BY_ID[self.task.currentData()]
        self.place = None
        if not source:
            tab = self.w.tab()
            if tab and t.needs in ("selection", "document"):
                f, (a, b) = tab.path, tab.selection()
                text = tab.text()
                if t.needs == "document":
                    a, b = 0, len(text)
                elif a == b:
                    from ..latex.format import paragraph_span

                    a, b = paragraph_span(text, a, b)
                source = text[a:b]
                self.place = (f, a, b, source)
        if t.needs == "selection" and not source.strip():
            self.w.say("Select the text first.")
            return None
        if t.needs != "selection" and not source.strip() and not self.extra.toPlainText().strip():
            self.w.say("Describe what you want first.")
            return None
        req = assist.request(t.id, source, self.extra.toPlainText().strip(), context)
        if not self._consent(prov, req):
            return None
        self.out.setPlainText("")
        self.acts.hide()
        self.prop = None
        self.go.setEnabled(False)
        self.stop.setEnabled(True)
        self.job = jobs.Job("Assistant")
        self.job.text.connect(self._stream)
        self.job.ended.connect(lambda: (self.go.setEnabled(True), self.stop.setEnabled(False)))
        self.job.cancelled.connect(lambda: self.out.append("\nStopped."))
        j = self.job
        jobs.start(lambda _: assist.run(prov, req, source, lambda s: j.text.emit(s), j.token), self._answer, lambda m, d: self.out.setPlainText(m), job=j)
        return None

    def _stream(self, s: str) -> None:
        c = self.out.textCursor()
        c.movePosition(QTextCursor.MoveOperation.End)
        c.insertText(s)

    def _consent(self, prov, req: assist.Request) -> bool:
        local = getattr(prov, "remote", True) is False
        cfg = self.w.project.config if self.w.project else None
        if local or cfg and cfg.ai_consent:
            return True
        d = QDialog(self.w)
        d.setWindowTitle("Send text to an outside service?")
        d.resize(700, 520)
        v = QVBoxLayout(d)
        v.addWidget(note(f"<b>{html.escape(prov.destination)}</b> will receive exactly the text below. Unpublished work leaves this computer when you send it."))
        t = QPlainTextEdit()
        t.setReadOnly(True)
        t.setFont(theme.mono(9.5))
        t.setPlainText(f"[Instructions]\n{req.system}\n\n[Message]\n{req.user}")
        v.addWidget(t, 1)
        always = QCheckBox("Do not ask again for this project")
        always.setVisible(cfg is not None)
        v.addWidget(always)
        buttons(d, "Send")
        ok = d.exec() == QDialog.DialogCode.Accepted
        if ok and always.isChecked() and cfg:
            cfg.ai_consent = True
            cfg.save(self.w.project.root)
        return ok

    def _answer(self, p: assist.Proposal) -> None:
        self.prop = p
        o = []
        if p.alarms:
            o.append(f"<p style='color:{theme.C['warning']}'><b>Check before you apply:</b><br>" + "<br>".join(map(html.escape, p.alarms)) + "</p>")
        if p.note:
            o.append("<p style='white-space:pre-wrap'>" + html.escape(p.note) + "</p>")
        if p.new and p.old and p.task.edits:
            o.append("<pre style='white-space:pre-wrap'>")
            i = 0
            for h in p.hunks:
                o.append(html.escape(p.old[i : h.a0]))
                if h.old:
                    o.append(f"<span style='background:{theme.C['del']};text-decoration:line-through'>{html.escape(h.old)}</span>")
                if h.new:
                    o.append(f"<span style='background:{theme.C['add']}'>{html.escape(h.new)}</span>")
                i = h.a1
            o.append(html.escape(p.old[i:]) + "</pre>")
            if not p.hunks:
                o.append("<p>No change is needed.</p>")
        elif p.new:
            o.append(f"<pre style='white-space:pre-wrap;background:{theme.C['add']}'>{html.escape(p.new)}</pre>")
        self.out.setHtml("".join(o))
        self.acts.setVisible(bool(p.new) and p.new != p.old)

    def _apply(self) -> None:
        p = self.prop
        if not p:
            return
        if p.task.edits and self.place:
            f, a, b, old = self.place
            t = self.w.project.text(f) if self.w.project else self.w.tab().text()
            if t[a:b] != old:
                k = t.find(old)
                if k < 0 or t.find(old, k + 1) >= 0:
                    self.w.say("The text was changed in the meantime. Prepare the request again.")
                    return
                a, b = k, k + len(old)
            self.w.edit_file(f, [Edit(a, b, p.new)])
            self.w.goto(str(f), a, a + len(p.new))
        else:
            self.w.insert_text(p.new)
        self._drop()

    def _compare(self) -> None:
        if self.prop:
            CompareDialog(self.w, self.prop.old, self.prop.new, ("Your text", "Proposal"), "Assistant").show()

    def _drop(self) -> None:
        self.prop = None
        self.acts.hide()
        self.out.clear()
