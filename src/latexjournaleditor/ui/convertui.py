"""The conversion assistant: choose, review the plan, convert, compare."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..convert.engine import Conversion, Converter
from ..core.fsutil import read_text
from ..templates.catalog import BY_ID, CATALOG
from ..templates.library import Library
from . import jobs, theme
from .compare import PdfCompare, TextCompare
from .dialogs import note


class ConvertDialog(QDialog):
    opened = Signal(object)  # the converted project folder

    def __init__(self, parent, settings, dist, source: Path | None = None, template: str = "", on_missing=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Convert to another journal")
        self.resize(1180, 800)
        self.s, self.dist, self.on_missing = settings, dist, on_missing
        self.job: jobs.Job | None = None
        self.conv: Converter | None = None
        self.result_: Conversion | None = None
        v = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setObjectName("h1")
        v.addWidget(self.title)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        for p in (self._choose(), self._plan(), self._run(), self._done()):
            self.stack.addWidget(p)
        h = QHBoxLayout()
        v.addLayout(h)
        self.msg = note("")
        h.addWidget(self.msg, 1)
        self.back = QPushButton("Back")
        self.next = QPushButton("Analyse")
        self.next.setObjectName("primary")
        self.next.setDefault(True)
        self.stop = QPushButton("Cancel")
        for b in (self.back, self.next, self.stop):
            h.addWidget(b)
        self.back.clicked.connect(lambda: self._go(0 if self.stack.currentIndex() == 1 else 1))
        self.next.clicked.connect(self._next)
        self.stop.clicked.connect(self._cancel)
        if source:
            self.src.setText(str(source))
        if template:
            i = self.tpl.findData(template)
            if i >= 0:
                self.tpl.setCurrentIndex(i)
            else:
                self._own(Path(template))
        self._target()
        self._go(0)

    # -- page 1 --
    def _choose(self) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        g.setVerticalSpacing(8)
        self.src, self.out = QLineEdit(), QLineEdit()
        self.tpl = QComboBox()
        self.fill()
        self.tpl.currentIndexChanged.connect(self._target)
        self.src.textChanged.connect(self._target)

        def b(t: str, fn) -> QPushButton:
            x = QPushButton(t)
            x.clicked.connect(lambda: fn())
            return x

        rows = [("Manuscript", self.src, [b("Folder...", self._src_dir), b("ZIP or .tex file...", self._src_file)]), ("Journal template", self.tpl, [b("Folder...", lambda: self._own_ask(True)), b("ZIP or class file...", lambda: self._own_ask(False))]), ("Save the new project in", self.out, [b("Folder...", self._out_dir)])]
        for i, (t, e, bs) in enumerate(rows):
            g.addWidget(QLabel(t), i * 2, 0)
            g.addWidget(e, i * 2, 1)
            for k, x in enumerate(bs):
                g.addWidget(x, i * 2, 2 + k)
        self.tinfo = note("")
        g.addWidget(self.tinfo, 3, 1, 1, 3)
        self.get = QPushButton("Download the official template")
        self.get.clicked.connect(self._download)
        g.addWidget(self.get, 4 + 3, 1, Qt.AlignmentFlag.AlignLeft)
        self.orig = QCheckBox("Also build the original, for the page comparison")
        self.orig.setChecked(True)
        self.zip = QCheckBox("Make a ZIP file of the result")
        self.zip.setChecked(True)
        g.addWidget(self.orig, 8, 1)
        g.addWidget(self.zip, 9, 1)
        g.addWidget(note("Your manuscript is only read. The result is always a separate project, and you see the plan before anything is written."), 10, 1, 1, 3)
        g.setRowStretch(11, 1)
        g.setColumnStretch(1, 1)
        return w

    def fill(self) -> None:
        self.tpl.clear()
        lib = Library()
        for e in CATALOG:
            have = lib.latest(e.id)
            if have:
                self.tpl.addItem(f"{e.name}  (official template {have.version})", e.id)
            elif e.skeleton:
                self.tpl.addItem(f"{e.name}  (starter layout, class from TeX Live)", e.id)
            else:
                self.tpl.addItem(f"{e.name}  (import the publisher's ZIP first)", e.id)
        for s in lib.stored():
            if s.id not in BY_ID:
                self.tpl.addItem(f"{s.name}  (your template)", s.id)

    def _src_dir(self) -> None:
        if d := QFileDialog.getExistingDirectory(self, "Manuscript folder", self.src.text()):
            self.src.setText(d)

    def _src_file(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Manuscript", self.src.text(), "Manuscript (*.zip *.tex)")
        if f:
            self.src.setText(f)

    def _out_dir(self) -> None:
        if d := QFileDialog.getExistingDirectory(self, "Folder for the new project", str(Path(self.out.text()).parent)):
            self.out.setText(str(Path(d) / f"{Path(self.src.text()).stem}-{self._tid()}"))

    def _own_ask(self, folder: bool) -> None:
        f = QFileDialog.getExistingDirectory(self, "Template folder") if folder else QFileDialog.getOpenFileName(self, "Template", "", "Template (*.zip *.cls *.sty *.tex *.dtx)")[0]
        if f:
            self._own(Path(f))

    def _own(self, p: Path) -> None:
        self.tpl.addItem(f"{p.name}  (from {p.parent})", str(p))
        self.tpl.setCurrentIndex(self.tpl.count() - 1)

    def _tid(self) -> str:
        d = str(self.tpl.currentData() or "")
        return Path(d).stem if "\\" in d or "/" in d else d

    def _target(self, *_) -> None:
        d = str(self.tpl.currentData() or "")
        e = BY_ID.get(d)
        have = e and Library().latest(e.id)
        t = ""
        if e:
            t = (e.note + " " if e.note else "") + f'<a href="{e.url}">Publisher page</a>'
            if e.licence:
                t += f". Licence of the template: {e.licence}."
        self.tinfo.setText(t)
        self.get.setVisible(bool(e and e.ctan and not have))
        s = self.src.text().strip()
        if s:
            p = Path(s)
            base = p.parent if p.parent != p else p
            o, k = base / f"{p.stem}-{self._tid()}", 2
            while o.exists():
                o, k = base / f"{p.stem}-{self._tid()}-{k}", k + 1
            self.out.setText(str(o))

    def _download(self) -> None:
        id = self.tpl.currentData()
        self.get.setEnabled(False)

        def done(s) -> None:
            self.get.setEnabled(True)
            self.fill()
            self.tpl.setCurrentIndex(self.tpl.findData(id))
            self.msg.setText(f"Stored {s.name} {s.version}.")

        def bad(m: str, _d: str) -> None:
            self.get.setEnabled(True)
            self.msg.setText(m)

        j = jobs.Job("Downloading a template")
        j.progress.connect(lambda m, f: self.msg.setText(f"{m} {f * 100:.0f} %" if f >= 0 else m))
        jobs.start(lambda j: Library().download(id, lambda m, f: j.progress.emit(m, f)), done, bad, job=j)

    # -- page 2 --
    def _plan(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.sum = note("")
        v.addWidget(self.sum)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Change", "Details", "Where"])
        self.tree.setWordWrap(True)
        self.tree.setColumnWidth(0, 500)
        self.tree.setColumnWidth(1, 440)
        v.addWidget(self.tree, 1)
        v.addWidget(note("Steps with a checkbox can be switched off. Items marked for review need your decision after the conversion."))
        return w

    def _fill_plan(self) -> None:
        self.tree.clear()
        areas: dict[str, QTreeWidgetItem] = {}
        c = self.conv
        self.sum.setText(f"<b>{c.ms.cls or 'article'}</b> to <b>{c.pr.cls}</b>. {len(c.plan.items)} steps. " + " ".join(c.pr.unsure[:3]))
        self.tree.setColumnHidden(2, not any(i.where for i in c.plan.items))
        for it in c.plan.items:
            a = areas.get(it.area)
            if a is None:
                a = areas[it.area] = QTreeWidgetItem([it.area])
                f = a.font(0)
                f.setBold(True)
                a.setFont(0, f)
                self.tree.addTopLevelItem(a)
                a.setExpanded(True)
            r = QTreeWidgetItem([it.text, it.detail, it.where])
            r.setToolTip(0, it.text)
            r.setToolTip(1, it.detail)
            if it.review:
                r.setIcon(0, theme.icon("mdi6.alert-outline", "warning"))
            if it.optional:
                r.setCheckState(0, Qt.CheckState.Checked if it.enabled else Qt.CheckState.Unchecked)
                r.setData(0, Qt.ItemDataRole.UserRole, it)
            a.addChild(r)

    def _read_plan(self) -> None:
        for i in range(self.tree.topLevelItemCount()):
            a = self.tree.topLevelItem(i)
            for k in range(a.childCount()):
                if it := a.child(k).data(0, Qt.ItemDataRole.UserRole):
                    it.enabled = a.child(k).checkState(0) == Qt.CheckState.Checked

    # -- page 3 --
    def _run(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addStretch(1)
        self.step = QLabel()
        self.step.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.step)
        self.bar = QProgressBar()
        v.addWidget(self.bar)
        v.addStretch(2)
        return w

    # -- page 4 --
    def _done(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.verdict = note("")
        v.addWidget(self.verdict)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs, 1)
        self.todo = QTreeWidget()
        self.todo.setHeaderHidden(True)
        self.todo.setWordWrap(True)
        self.rep = QTextBrowser()
        self.rep.setOpenExternalLinks(True)
        self.txt = TextCompare(self.s, "Original (all files joined)", "Converted")
        self.pdf = PdfCompare()
        for t, x in (("To review", self.todo), ("Report", self.rep), ("Compare the source", self.txt), ("Compare the pages", self.pdf)):
            self.tabs.addTab(x, t)
        return w

    def _show(self, r: Conversion) -> None:
        self.result_ = r
        ok = r.build is not None and r.build.ok
        good = r.integrity is not None and all(x.ok for x in r.integrity.checks)
        t = [f"Saved in {r.out}."]
        t.append(f"The new article compiles: {r.build.pages} pages." if ok else "The new article does not compile yet. The errors are listed below." if r.build else "Not compiled: no LaTeX installation was found.")
        t.append(("All content was found again in the result." if all(x.result == "same" for x in r.integrity.checks) else "The text of every section is there word for word. Some text from the old title page or the author notes was left out or saved in the extras folder; the report lists it.") if good else "The content check found differences. See the report before you go on.")
        t.append("Your original files are unchanged." if r.source_intact else "Warning: the original files changed while the conversion was running.")
        self.verdict.setText(" ".join(t))
        self.todo.clear()
        for name, xs, ic, role in (("Decide or complete", r.review, "mdi6.alert-outline", "warning"), ("Repaired automatically", r.repairs, "mdi6.wrench-outline", "info"), ("Done", r.actions, "mdi6.check", "ok"), ("Notes", r.notes, "mdi6.information-outline", "info")):
            if xs:
                a = QTreeWidgetItem([f"{name} ({len(xs)})"])
                self.todo.addTopLevelItem(a)
                for x in xs:
                    c = QTreeWidgetItem([x])
                    c.setIcon(0, theme.icon(ic, role))
                    c.setToolTip(0, x)
                    a.addChild(c)
                a.setExpanded(name != "Done")
        if r.report:
            self.rep.setHtml(read_text(r.report.with_suffix(".html")) if r.report.with_suffix(".html").is_file() else read_text(r.report))
        self.txt.show_texts(r.ms.doc.text, read_text(r.main))
        self.pdf.load(r.original_build.pdf if r.original_build and r.original_build.ok else None, r.build.pdf if ok else None)

    # -- flow --
    def _go(self, i: int) -> None:
        self.stack.setCurrentIndex(i)
        self.title.setText(["Choose the manuscript and the journal", "Review the plan", "Working", "Result"][i])
        self.back.setVisible(i == 1)
        self.next.setVisible(i != 2)
        self.next.setText(["Analyse", "Convert", "", "Open the new project"][i])
        self.stop.setText("Close" if i == 3 else "Cancel")
        self.next.setEnabled(True)

    def _next(self) -> None:
        i = self.stack.currentIndex()
        if i == 0:
            self._analyse()
        elif i == 1:
            self._convert()
        elif i == 3:
            self.opened.emit(self.result_.out)
            self.accept()

    def _progress(self, m: str, i: int, n: int) -> None:
        self.job.progress.emit(m, i / n)

    def _start(self, fn, done, back: int) -> None:
        self.job = jobs.Job("Conversion")
        self.job.progress.connect(lambda m, f: (self.step.setText(m), self.bar.setValue(round(f * 100))))
        self.job.cancelled.connect(lambda: (self.msg.setText("Cancelled."), self._go(back)))
        self.bar.setRange(0, 100)

        def bad(m: str, d: str) -> None:
            self.msg.setText("")
            b = QMessageBox(QMessageBox.Icon.Warning, "Conversion", m, parent=self)
            b.setDetailedText(d)
            b.open()
            self._go(back)

        self._go(2)
        self.msg.setText("")
        jobs.start(fn, done, bad, job=self.job)

    def _analyse(self) -> None:
        s = Path(self.src.text().strip())
        if not self.src.text().strip() or not s.exists():
            self.msg.setText("Choose the manuscript first.")
            return
        d = str(self.tpl.currentData() or "")
        try:
            t, sample = (Path(d), "") if Path(d).exists() else Library().directory(d)
        except ValueError as e:
            self.msg.setText(str(e))
            return

        def work(j):
            if self.conv:
                self.conv.cleanup()
            self.conv = Converter(s, t, self.dist, sample=sample or None, progress=self._progress, token=j.token, on_missing=self.on_missing)
            return self.conv.analyse()

        self._start(work, lambda _: (self._fill_plan(), self._go(1)), 0)

    def _convert(self) -> None:
        self._read_plan()
        out = Path(self.out.text().strip())
        if out.exists() and any(out.iterdir()):
            self.msg.setText(f"{out} already exists and is not empty. Choose another folder.")
            return
        orig, zp = self.orig.isChecked(), self.zip.isChecked()

        def work(j):
            self.conv.token = j.token
            return self.conv.convert(out, build=self.dist is not None, compile_original=orig and self.dist is not None, make_zip=zp)

        self._start(work, lambda r: (self._show(r), self._go(3)), 1)

    def _cancel(self) -> None:
        if self.stack.currentIndex() == 2 and self.job:
            self.job.cancel()
            self.step.setText("Stopping...")
            return
        self.reject()

    def done(self, r: int) -> None:
        """Every way out ends here. The work copy of the manuscript is not kept."""
        clean = lambda: self.conv and self.conv.cleanup()
        if self.job and self.job.running:
            self.job.ended.connect(clean)
            self.job.cancel()
        if not (self.job and self.job.running):
            clean()
        super().done(r)

    @staticmethod
    def show_folder(p: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
