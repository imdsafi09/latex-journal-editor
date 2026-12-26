"""Bibliography, templates, LaTeX packages, settings and new projects."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..ai import providers
from ..biblio import refs
from ..biblio.bibtex import biblatex_to_bibtex, format_entry, parse_bib
from ..core.fsutil import read_text, write_atomic
from ..latex.edits import Edit
from ..project import archive
from ..templates.catalog import BY_ID, CATALOG
from ..templates.library import Library
from ..texenv import detect as tx
from ..texenv import provision
from ..texenv.packages import PackageError, PackageManager
from . import jobs, theme
from .dialogs import Picker, ask, buttons, combo, note, tool
from .panels import tree

ROLE = Qt.ItemDataRole.UserRole


class Window(QDialog):
    """A tool window that stays open beside the editor."""

    def __init__(self, w, title: str, size=(980, 640)):
        super().__init__(w, Qt.WindowType.Window)
        self.w = w
        self.setWindowTitle(title)
        self.resize(*size)
        self.v = QVBoxLayout(self)
        self.bar = QHBoxLayout()
        self.v.addLayout(self.bar)
        self.msg = note("")

    def fail(self, m: str, _d: str = "") -> None:
        self.msg.setObjectName("error")
        self.msg.setText(m)
        self.msg.style().polish(self.msg)

    def say(self, m: str) -> None:
        self.msg.setObjectName("dim")
        self.msg.setText(m)
        self.msg.style().polish(self.msg)


# -- bibliography ------------------------------------------------------------------------
class Bibliography(Window):
    FIELDS = ["author", "title", "journal", "booktitle", "year", "volume", "number", "pages", "publisher", "doi", "url", "editor", "note"]

    def __init__(self, w):
        super().__init__(w, "Bibliography", (1120, 720))
        self.file = QComboBox()
        self.file.setMinimumWidth(180)
        self.file.currentIndexChanged.connect(self.load)
        self.bar.addWidget(self.file)
        for t, ic, fn, tip in (("Add by DOI", "mdi6.identifier", self.by_doi, "Fetch the record from Crossref"), ("Search Crossref", "mdi6.web", self.crossref, ""), ("Import file", "mdi6.import", self.import_file, "BibTeX or RIS"),
                               ("From Zotero", "mdi6.bookshelf", self.zotero, "Take entries from the running Zotero program"), ("New entry", "mdi6.plus", self.new, "")):
            self.bar.addWidget(tool(t, ic, fn, tip, True))
        self.bar.addStretch(1)
        h = QHBoxLayout()
        self.v.addLayout(h)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Search the bibliography")
        self.find.textChanged.connect(self.fill)
        h.addWidget(self.find, 1)
        self.show_ = combo(["All entries", "Cited", "Not cited", "With problems", "Possible duplicates"])
        self.show_.currentIndexChanged.connect(self.fill)
        h.addWidget(self.show_)
        sp = QSplitter()
        self.v.addWidget(sp, 1)
        self.t = QTableWidget(0, 5)
        self.t.setHorizontalHeaderLabels(["Key", "Author", "Year", "Title", "Problems"])
        self.t.verticalHeader().hide()
        self.t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.t.setSortingEnabled(True)
        for i, x in enumerate((130, 150, 50, 260, 160)):
            self.t.setColumnWidth(i, x)
        self.t.horizontalHeader().setStretchLastSection(True)
        self.t.itemSelectionChanged.connect(self.edit)
        self.t.itemDoubleClicked.connect(lambda _: self.cite())
        sp.addWidget(self.t)
        e = QWidget()
        f = QFormLayout(e)
        self.type = combo(["article", "inproceedings", "book", "incollection", "phdthesis", "mastersthesis", "techreport", "misc", "online"], editable=True)
        self.key = QLineEdit()
        f.addRow("Type", self.type)
        f.addRow("Key", self.key)
        self.f: dict[str, QLineEdit] = {}
        for n in self.FIELDS:
            self.f[n] = QLineEdit()
            f.addRow({"doi": "DOI", "url": "URL", "booktitle": "Book title"}.get(n, n.capitalize()), self.f[n])
        self.more = QPlainTextEdit()
        self.more.setMaximumHeight(74)
        self.more.setPlaceholderText("Other fields, one per line: name = value")
        f.addRow("Other", self.more)
        self.probs = note("", "warn")
        f.addRow(self.probs)
        r = QHBoxLayout()
        for t, fn in (("Save entry", self.save), ("Complete from DOI", self.complete), ("Delete", self.delete)):
            b = QPushButton(t)
            b.clicked.connect(fn)
            r.addWidget(b)
        f.addRow(r)
        sp.addWidget(e)
        sp.setSizes([720, 400])
        r = QHBoxLayout()
        self.v.addLayout(r)
        for t, fn in (("Cite selected", self.cite), ("Remove entries that are not cited...", self.prune), ("Convert BibLaTeX fields to BibTeX", self.to_bibtex), ("Citation style...", w.bib_style)):
            b = QPushButton(t)
            b.clicked.connect(fn)
            r.addWidget(b)
        r.addStretch(1)
        self.v.addWidget(self.msg)
        self.cur = None
        self.refresh()

    # -- data --
    def path(self) -> Path | None:
        d = self.file.currentData()
        return Path(d) if d else None

    def text(self) -> str:
        p = self.path()
        return self.w.project.text(p) if p and p.is_file() else ""

    def refresh(self) -> None:
        p = self.w.project
        now = self.file.currentData()
        self.file.blockSignals(True)
        self.file.clear()
        fs = p.bib_files()
        fs += [f for f in p.files() if f.suffix.lower() == ".bib" and f not in fs]
        for f in fs:
            self.file.addItem(p.rel(f), str(f))
        i = self.file.findData(now)
        self.file.setCurrentIndex(max(i, 0) if fs else -1)
        self.file.blockSignals(False)
        self.load()

    def load(self, *_) -> None:
        b = parse_bib(self.text())
        self.bib = b
        p = self.w.project
        self.cited = {k for f in p.tex_files() for k, _ in p.parsed(f)[1].cites}
        self.bad: dict[str, list[str]] = {}
        line = {b_.start: b_.key for b_ in b.entries}
        starts = sorted(line)
        for d in refs.validate(b):
            pos = d.data.get("pos", -1)
            k = d.data.get("key") or next((line[s] for s in reversed(starts) if s <= pos), "")
            self.bad.setdefault(k, []).append(d.message)
        self.dup: dict[str, str] = {}
        for x, y, why in refs.duplicates(b.entries):
            self.dup[x.key] = self.dup[y.key] = f"{x.key} and {y.key}: {why}"
        self.fill()
        miss = sorted(self.cited - {e.key for e in b.entries} - (self.w.bibkeys or set()) - {"*"})
        self.say(f"{len(b.entries)} entries, {sum(e.key in self.cited for e in b.entries)} cited, {len(self.dup)} possible duplicates, {len(self.bad)} with problems." + (f" Cited but missing: {', '.join(miss[:12])}" if miss else ""))

    def fill(self, *_) -> None:
        keep = {self.t.item(i.row(), 0).data(ROLE) for i in self.t.selectedIndexes()}
        ws, how = self.find.text().lower().split(), self.show_.currentIndex()
        rows = []
        for e in self.bib.entries:
            on = (True, e.key in self.cited, e.key not in self.cited, e.key in self.bad, e.key in self.dup)[how]
            if on and all(x in (e.key + " " + " ".join(e.fields.values())).lower() for x in ws):
                rows.append(e)
        self.t.setSortingEnabled(False)
        self.t.blockSignals(True)
        self.t.setRowCount(len(rows))
        from ..latex.parser import to_plain

        for i, e in enumerate(rows):
            pr = "; ".join([*self.bad.get(e.key, []), *([self.dup[e.key]] if e.key in self.dup else [])])
            for j, s in enumerate((e.key, to_plain(e.get("author") or e.get("editor")), e.year, to_plain(e.get("title")), pr)):
                it = QTableWidgetItem(" ".join(s.split()))
                it.setToolTip(it.text())
                it.setData(ROLE, e.key)
                if j == 0:
                    it.setIcon(theme.icon("mdi6.check-circle-outline" if e.key in self.cited else "mdi6.circle-outline", "ok" if e.key in self.cited else "dim"))
                self.t.setItem(i, j, it)
        self.t.blockSignals(False)
        self.t.setSortingEnabled(True)
        for i in range(self.t.rowCount()):
            if self.t.item(i, 0).data(ROLE) in keep:
                self.t.selectRow(i)
                break
        else:
            if rows:
                self.t.selectRow(0)

    def keys(self) -> list[str]:
        return list(dict.fromkeys(self.t.item(i.row(), 0).data(ROLE) for i in self.t.selectedIndexes()))

    def entry(self, k: str):
        return next((e for e in self.bib.entries if e.key == k), None)

    def edit(self) -> None:
        ks = self.keys()
        e = self.cur = self.entry(ks[0]) if ks else None
        if not e:
            return
        self.type.setEditText(e.type)
        self.key.setText(e.key)
        fs = {k.lower(): v for k, v in e.fields.items()}
        for n, x in self.f.items():
            x.setText(" ".join(fs.pop(n, "").split()))
            x.setCursorPosition(0)
        self.more.setPlainText("\n".join(f"{k} = {' '.join(v.split())}" for k, v in fs.items()))
        self.probs.setText("\n".join(self.bad.get(e.key, []) + ([self.dup[e.key]] if e.key in self.dup else [])))

    # -- changes: always through the editor buffer, so undo works --
    def put(self, edits: list[Edit]) -> None:
        self.w.edit_file(self.path(), edits)
        self.load()

    def append(self, text: str) -> None:
        """Add entries, never replacing one that exists."""
        if not self.path():
            p = self.w.project
            f = (p.main.parent if p.main else p.root) / "references.bib"
            if not f.exists():
                write_atomic(f, b"")
            self.w.project_changed()
            self.refresh()
            self.file.setCurrentIndex(self.file.findData(str(f)))
        have = {e.key for e in self.bib.entries}
        dois = {e.get("doi").lower() for e in self.bib.entries if e.get("doi")}
        new, skipped, out = [], [], []
        for e in parse_bib(text).entries:
            if e.get("doi") and e.get("doi").lower() in dois:
                skipped.append(e.key)
                continue
            k = e.key or refs.make_key(e.fields, have)
            if k in have:
                k = refs.make_key(e.fields, have)
            have.add(k)
            new.append(k)
            out.append(format_entry(e.type, k, e.fields))
        t = self.text()
        if out:
            self.put([Edit(len(t), len(t), ("" if not t or t.endswith("\n\n") else "\n" if t.endswith("\n") else "\n\n") + "\n".join(x.rstrip() + "\n" for x in out))])
        self.say((f"Added {', '.join(new)}." if new else "Nothing was added.") + (f" Already there (same DOI): {', '.join(skipped)}." if skipped else ""))
        for i in range(self.t.rowCount()):
            if new and self.t.item(i, 0).data(ROLE) == new[0]:
                self.t.selectRow(i)

    def new(self) -> None:
        k, ok = QInputDialog.getText(self, "New entry", "Key:")
        if ok and k.strip():
            self.append(format_entry("article", k.strip(), {"author": "", "title": "", "journal": "", "year": ""}))

    def save(self) -> None:
        e = self.cur
        if not e:
            return
        k = self.key.text().strip()
        if not k or re.search(r'[\s,{}"#%\\~]', k):
            return self.fail("The key must not be empty or contain spaces, commas or braces.")
        if k != e.key and self.entry(k):
            return self.fail(f"The key {k} is already used.")
        fs = {n: x.text().strip() for n, x in self.f.items() if x.text().strip()}
        for ln in self.more.toPlainText().splitlines():
            if "=" in ln:
                a, b = ln.split("=", 1)
                if a.strip() and b.strip():
                    fs[a.strip().lower()] = b.strip()
        from ..latex.format import _balanced

        if bad := [n for n, x in fs.items() if not _balanced(x)]:
            return self.fail(f"The braces in {', '.join(bad)} do not match.")
        # Field order of the entry is kept
        order = [x.lower() for x in e.fields if x.lower() in fs] + [x for x in fs if x not in {y.lower() for y in e.fields}]
        self.put([Edit(e.start, e.end, format_entry(self.type.currentText().strip() or e.type, k, {x: fs[x] for x in order}).rstrip())])
        if k != e.key and e.key in self.cited and ask(self, "Rename key", f"Also rename {e.key} to {k} in all citations?", "Rename"):
            self.w.rename_key(e.key, k)
            self.load()
        self.say("Saved.")
        return None

    def delete(self) -> None:
        ks = self.keys()
        used = [k for k in ks if k in self.cited]
        if ks and ask(self, "Delete", f"Delete {len(ks)} entr{'y' if len(ks) == 1 else 'ies'}?", "Delete", detail=f"Still cited: {', '.join(used)}" if used else ""):
            self._cut(ks)

    def _cut(self, ks: list[str]) -> None:
        t = self.text()
        es = []
        for e in self.bib.entries:
            if e.key in ks:
                b = e.end
                while b < len(t) and t[b] in " \t\r\n":
                    b += 1
                es.append(Edit(e.start, b, ""))
        self.put(es)

    def prune(self) -> None:
        ks = [e.key for e in self.bib.entries if e.key not in self.cited]
        if "*" in self.cited:
            return self.say("The document uses \\nocite{*}, so every entry is used.")
        if ks and ask(self, "Remove entries", f"Remove {len(ks)} entries that are not cited?", "Remove", detail=", ".join(ks[:40])):
            self._cut(ks)
        return None

    def to_bibtex(self) -> None:
        t, n = biblatex_to_bibtex(self.text())
        if n:
            self.put([Edit(0, len(self.text()), t)])
        self.say(f"{n} fields or types converted." if n else "The file has no BibLaTeX fields.")

    def cite(self) -> None:
        if ks := self.keys():
            self.w.insert_cite(ks)

    # -- sources --
    def by_doi(self) -> None:
        s, ok = QInputDialog.getMultiLineText(self, "Add by DOI", "One or more DOIs or doi.org links. They are sent to Crossref.")
        ds = [x for x in re.split(r"[\s,;]+", s) if x]
        if not ok or not ds:
            return
        taken, mail = {e.key for e in self.bib.entries}, self.w.settings.get("crossref.mailto")

        def work(j):
            out, bad = [], []
            for d in ds:
                try:
                    out.append(refs.by_doi(d, taken, mail))
                    taken.update(e.key for e in parse_bib(out[-1]).entries)
                except refs.LookupFailed as e:
                    bad.append(str(e))
            return out, bad

        self.say("Asking Crossref...")
        jobs.start(work, lambda r: (r[0] and self.append("\n".join(r[0])), r[1] and self.fail("; ".join(r[1]))), self.fail)

    def complete(self) -> None:
        """Fill only empty fields; never replace what the author wrote."""
        d = self.f["doi"].text().strip()
        if not d:
            return self.fail("This entry has no DOI.")

        def done(t: str) -> None:
            n = []
            for k, v in parse_bib(t).entries[0].fields.items():
                k = k.lower()
                if k in self.f and not self.f[k].text().strip():
                    self.f[k].setText(v)
                    n.append(k)
            self.say(f"Filled {', '.join(n)}. Check and save the entry." if n else "Crossref has nothing to add.")

        jobs.start(lambda j: refs.by_doi(d, set(), self.w.settings.get("crossref.mailto")), done, self.fail)
        return None

    def crossref(self) -> None:
        q, ok = QInputDialog.getText(self, "Search Crossref", "Title, author or both. The text is sent to Crossref.")
        if not ok or not q.strip():
            return

        def done(rs) -> None:
            if not rs:
                return self.say("Crossref found nothing.")
            d = Picker(self, "Crossref", [(str(i), f.get("title", "?"), f"{f.get('author', '')[:120]}  {f.get('year', '')}  {f.get('journal') or f.get('booktitle', '')}  {f.get('doi', '')}") for i, (_, f) in enumerate(rs)], True, ok="Add")
            if d.exec():
                have = {e.key for e in self.bib.entries}
                out = []
                for i in d.values():
                    t, f = rs[int(i)]
                    k = refs.make_key(f, have)
                    have.add(k)
                    out.append(format_entry(t, k, f))
                self.append("\n".join(out))
            return None

        self.say("Asking Crossref...")
        jobs.start(lambda j: refs.search(q, 15, self.w.settings.get("crossref.mailto")), done, self.fail)

    def import_file(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Import references", "", "References (*.bib *.ris *.txt)")
        if f:
            t = read_text(Path(f))
            self.append(refs.ris_to_bibtex(t) if re.search(r"^TY  - ", t, re.M) else t)

    def zotero(self) -> None:
        def done(t: str) -> None:
            es = parse_bib(t).entries
            if not es:
                return self.say("Zotero has no matching entries.")
            d = Picker(self, "Zotero", [(e.key, refs.label(e), e.key) for e in es], True, ok="Add")
            if d.exec():
                ks = set(d.values())
                self.append("\n".join(format_entry(e.type, e.key, e.fields) for e in es if e.key in ks))
            return None

        def work(j):
            if not refs.zotero_running():
                raise refs.LookupFailed("Zotero does not answer. Start Zotero and allow other applications to talk to it (Settings, Advanced).")
            return refs.zotero_search()

        jobs.start(work, done, self.fail)


# -- templates ---------------------------------------------------------------------------
class Templates(Window):
    convert = Signal(str)
    create = Signal(str)

    def __init__(self, w):
        super().__init__(w, "Journal templates", (1000, 640))
        self.lib = Library()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Search by journal, publisher or class")
        self.find.textChanged.connect(self.fill)
        self.bar.addWidget(self.find, 1)
        self.bar.addWidget(tool("Import ZIP or class", "mdi6.zip-box-outline", lambda: self.add(False), "", True))
        self.bar.addWidget(tool("Import folder", "mdi6.folder-plus-outline", lambda: self.add(True), "", True))
        sp = QSplitter()
        self.v.addWidget(sp, 1)
        self.t = tree(["Template", "Publisher", "Stored version"])
        self.t.setRootIsDecorated(True)
        self.t.setColumnWidth(0, 330)
        self.t.setColumnWidth(1, 160)
        self.t.itemSelectionChanged.connect(self.show_)
        sp.addWidget(self.t)
        r = QWidget()
        v = QVBoxLayout(r)
        self.name = QLabel()
        self.name.setObjectName("h2")
        self.name.setWordWrap(True)
        self.info = note("", "text")
        v.addWidget(self.name)
        v.addWidget(self.info)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Your notes for this journal")
        self.notes.setMaximumHeight(90)
        v.addWidget(self.notes)
        self.b = {}
        for k, t, fn in (("save", "Save notes", self.save), ("get", "Download the official template", self.download), ("page", "Open the publisher's page", self.page), ("new", "New manuscript from this template", lambda: self.create.emit(self.id())), ("conv", "Convert a manuscript to this template", lambda: self.convert.emit(self.id())),
                         ("fav", "Add to favourites", self.fav), ("dir", "Show files", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cur()[1].path)))), ("rm", "Remove the stored version...", self.remove)):
            b = self.b[k] = QPushButton(t)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            v.addWidget(b)
        v.addStretch(1)
        sp.addWidget(r)
        sp.setSizes([640, 360])
        self.v.addWidget(self.msg)
        self.fill()

    def fill(self, *_) -> None:
        now = self.id()
        self.t.clear()
        rows = self.lib.search(self.find.text())
        rows.sort(key=lambda r: not (r[1] and r[1].favourite))
        every = self.lib.stored()
        for e, s in rows:
            i = QTreeWidgetItem([e.name if e else s.name, e.publisher if e else s.publisher or "Own template", s.version if s else ""])
            i.setData(0, ROLE, (e, s))
            i.setIcon(0, theme.icon("mdi6.star" if s and s.favourite else "mdi6.check-circle-outline" if s else "mdi6.file-outline" if e and e.skeleton else "mdi6.link-variant", "accent" if s else "dim"))
            self.t.addTopLevelItem(i)
            for o in every:
                if s and o.id == s.id and o.path != s.path:
                    c = QTreeWidgetItem([f"{o.name} (older)", "", o.version])
                    c.setData(0, ROLE, (e, o))
                    i.addChild(c)
            if (e.id if e else s.id) == now:
                self.t.setCurrentItem(i)
        if not self.t.currentItem() and self.t.topLevelItemCount():
            self.t.setCurrentItem(self.t.topLevelItem(0))

    def cur(self):
        i = self.t.currentItem()
        return i.data(0, ROLE) if i else (None, None)

    def id(self) -> str:
        e, s = self.cur()
        return e.id if e else s.id if s else ""

    def show_(self) -> None:
        e, s = self.cur()
        if not e and not s:
            return
        self.name.setText(e.name if e else s.name)
        t = []
        if e:
            t.append(f"Class: {e.cls}")
            if e.licence:
                t.append(f"Licence: {e.licence}")
            if e.note:
                t.append(e.note)
        t.append(f"Stored: version {s.version}, added {s.added[:10]}, from {s.source}" if s else "Not stored. The starter layout with the class from TeX Live is used until you download the official template." if e.skeleton else "Not stored.")
        if e and e.rules:
            t.append("<b>Publisher rules that the journal check uses</b><br>" + "<br>".join(f'{r.text} (<a href="{r.url}">source</a>)' for r in e.rules))
        self.info.setText("<br><br>".join(t))
        self.notes.setPlainText(s.notes if s else "")
        ready = bool(s or e and e.skeleton)
        for k, on in (("save", bool(s)), ("get", bool(e and e.ctan)), ("page", bool(e)), ("new", ready), ("conv", ready), ("fav", bool(s)), ("dir", bool(s)), ("rm", bool(s))):
            self.b[k].setVisible(on)
        self.notes.setVisible(bool(s))
        self.b["get"].setText("Look for a newer version" if s else "Download the official template")
        self.b["fav"].setText("Remove from favourites" if s and s.favourite else "Add to favourites")

    def save(self) -> None:
        self.lib.update_meta(self.cur()[1], notes=self.notes.toPlainText())
        self.fill()

    def fav(self) -> None:
        s = self.cur()[1]
        self.lib.update_meta(s, favourite=not s.favourite)
        self.fill()

    def page(self) -> None:
        QDesktopServices.openUrl(QUrl(self.cur()[0].url))

    def download(self) -> None:
        e, s = self.cur()
        self.b["get"].setEnabled(False)
        j = jobs.Job("Downloading a template")
        j.progress.connect(lambda m, f: self.say(f"{m} {f * 100:.0f} %" if f >= 0 else m))
        j.ended.connect(lambda: self.b["get"].setEnabled(True))
        jobs.start(lambda j: self.lib.download(e.id, lambda m, f: j.progress.emit(m, f)), lambda n: (self.say("You already have the newest version." if s and n.path == s.path else f"Stored version {n.version}."), self.fill()), self.fail, job=j)

    def add(self, folder: bool) -> None:
        f = QFileDialog.getExistingDirectory(self, "Template folder") if folder else QFileDialog.getOpenFileName(self, "Template", "", "Template (*.zip *.cls *.tex *.dtx)")[0]
        if not f:
            return
        rows = [("", f"Another journal: {Path(f).stem}")] + [(e.id, e.name) for e in CATALOG]
        d = Picker(self, "Which journal is it for?", [(i, n, "") for i, n in rows], ok="Import")
        if not d.exec() or not d.values():
            return
        id = d.values()[0]
        nm = BY_ID[id].name if id else ""
        if not id:
            nm, ok = QInputDialog.getText(self, "Import a template", "Name of the journal or template:", text=Path(f).stem)
            if not ok or not nm.strip():
                return
        jobs.start(lambda j: self.lib.add(Path(f), nm.strip(), BY_ID[id].publisher if id else "", id), lambda s: (self.fill(), self.say(f"Stored {s.name}.")), self.fail)

    def remove(self) -> None:
        s = self.cur()[1]
        if ask(self, "Remove template", f"Remove the stored files of {s.name} {s.version}?", "Remove", detail="Projects that you made with it are not changed."):
            self.lib.remove(s)
            self.fill()


# -- LaTeX -------------------------------------------------------------------------------
class TexSetup(QDialog):
    """Install the private LaTeX distribution."""

    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Install LaTeX")
        self.setMinimumWidth(560)
        self.s, self.job, self.ok = settings, None, False
        v = QVBoxLayout(self)
        v.addWidget(note("LaTeX Journal Editor can install its own TeX Live from CTAN. It does not touch other LaTeX installations, needs no administrator rights, and is kept in the program's own data folder.", "text"))
        self.scheme = combo([(f"Publishing: journal classes, fonts and all common packages ({provision.SIZES['publishing']})", "publishing"), (f"Compact: enough for most articles; more is installed when needed ({provision.SIZES['compact']})", "compact")], "compact")
        v.addWidget(self.scheme)
        self.st = note("")
        v.addWidget(self.st)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        v.addWidget(self.bar)
        self.bb = buttons(self, "Install")
        self.bb.accepted.disconnect()
        self.bb.accepted.connect(self.go)

    def go(self) -> None:
        self.bb.button(self.bb.StandardButton.Ok).setEnabled(False)
        self.bar.show()
        self.scheme.setEnabled(False)
        k = self.scheme.currentData()
        self.job = jobs.Job("Installing LaTeX")
        self.job.progress.connect(self._p)
        self.job.cancelled.connect(lambda: super(TexSetup, self).reject())
        jobs.start(lambda j: provision.install(k, repository=self.s.get("tex.repository"), progress=lambda m, f: j.progress.emit(m, f), token=j.token), self._done, self._bad, job=self.job)

    def _p(self, m: str, f: float) -> None:
        self.st.setText(m)
        self.bar.setRange(0, 0 if f < 0 else 1000)
        if f >= 0:
            self.bar.setValue(round(f * 1000))

    def _done(self, _) -> None:
        self.ok = True
        self.job = None
        self.accept()

    def _bad(self, m: str, _d: str) -> None:
        self.st.setText(m + " You can try again; finished downloads are used again.")
        self.bar.hide()
        self.scheme.setEnabled(True)
        self.bb.button(self.bb.StandardButton.Ok).setEnabled(True)
        self.job = None

    def reject(self) -> None:
        if self.job and self.job.running:
            self.job.cancel()
            self.st.setText("Stopping...")
            return
        super().reject()


class Packages(Window):
    def __init__(self, w):
        super().__init__(w, "LaTeX packages", (980, 660))
        self.head = note("", "text")
        self.bar.addWidget(self.head, 1)
        b = QPushButton("Install LaTeX...")
        b.clicked.connect(lambda: (w.install_tex(), self.refresh()))
        self.bar.addWidget(b)
        self.tabs = QTabWidget()
        self.v.addWidget(self.tabs, 1)

        def page(title: str, heads: list[str], acts: list[tuple[str, object]], entry: str = "") -> tuple[object, QLineEdit | None]:
            x = QWidget()
            q = QVBoxLayout(x)
            h = QHBoxLayout()
            q.addLayout(h)
            e = None
            if entry:
                e = QLineEdit()
                e.setPlaceholderText(entry)
                h.addWidget(e, 1)
            for t, fn in acts:
                c = QPushButton(t)
                c.clicked.connect(lambda _=False, fn=fn: fn())
                h.addWidget(c)
            if not entry:
                h.addStretch(1)
            t = tree(heads)
            t.setColumnWidth(0, 240)
            t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            q.addWidget(t, 1)
            self.tabs.addTab(x, title)
            return t, e

        self.proj, _ = page("This project", ["Package", "State", "Used in"], [("Install missing", self.missing), ("Record versions", self.lock), ("Refresh", self.refresh)])
        self.found, self.q = page("Find and install", ["Package", "State", "Description"], [("Search", self.search), ("Install selected", self.install)], "Package name, or a file such as siunitx.sty")
        self.q.returnPressed.connect(self.search)
        self.up, _ = page("Updates", ["Package", "Installed", "Available"], [("Look for updates", self.updates), ("Update selected", lambda: self.update_(False)), ("Update all", lambda: self.update_(True))])
        self.back, _ = page("Go back to an older version", ["Package", "Saved versions"], [("Refresh", self.backups), ("Restore selected", self.rollback)])
        self.have, self.hq = page("Installed", ["Package", "Revision"], [("List", self.installed), ("Remove selected", self.remove)], "Filter")
        self.hq.textChanged.connect(self._hide)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setFont(theme.mono(9))
        self.out.setMaximumHeight(120)
        self.v.addWidget(self.out)
        h = QHBoxLayout()
        self.v.addLayout(h)
        h.addWidget(self.msg, 1)
        self.stop = QPushButton("Stop")
        self.stop.setEnabled(False)
        self.stop.clicked.connect(lambda: self.job and self.job.cancel())
        h.addWidget(self.stop)
        self.job = None
        self.refresh()

    def pm(self) -> PackageManager:
        if not self.w.dist:
            raise PackageError("No LaTeX installation was found. Install LaTeX first.")
        return PackageManager(self.w.dist, self.w.settings.get("tex.repository"))

    def refresh(self) -> None:
        d = self.w.dist
        self.head.setText(f"{d.name}, {d.bindir}" if d else "No LaTeX installation was found.")
        self.proj.clear()
        p = self.w.project
        if not p or not p.main:
            return
        seen: dict[str, str] = {}
        for f in p.tex_files():
            for n, _, _ in p.parsed(f)[1].packages:
                seen.setdefault(n, p.rel(f))
        pinned = p.config.pinned_packages
        changed = {}
        if pinned and d and d.kind == "texlive":
            from ..texenv.packages import version_changes

            changed = version_changes(d, pinned)
        for n, f in seen.items():
            local = any(x.name == n + ".sty" for x in p.files())
            ok = local or bool(d and d.has_package(n))
            state = "in the project" if local else "installed" if ok else "missing"
            if n in changed:
                state += f", recorded {pinned[n]}, now {changed[n]}"
            i = QTreeWidgetItem([n, state, f])
            i.setData(0, ROLE, ok)
            good = ok and n not in changed
            i.setIcon(0, theme.icon("mdi6.check" if good else "mdi6.alert", "ok" if good else "warning"))
            self.proj.addTopLevelItem(i)

    def run(self, what: str, fn, done, change: bool = False) -> None:
        if self.job and self.job.running:
            return self.say("Another task is still running.")
        try:
            pm = self.pm()
        except PackageError as e:
            return self.fail(str(e))
        if change and not pm.dist.private and not ask(self, what, f"Change your own LaTeX installation ({pm.dist.name})?", "Change it", detail=str(pm.dist.bindir)):
            return None
        self.say(what + "...")
        self.stop.setEnabled(True)
        j = self.job = jobs.Job(what)
        j.text.connect(self.out.appendPlainText)
        j.ended.connect(lambda: self.stop.setEnabled(False))
        j.cancelled.connect(lambda: self.say("Stopped."))

        def ok(r) -> None:
            self.say("Finished.")
            if change:
                pm.dist.invalidate()
                self.w.recheck()
                self.refresh()
            done(r)

        jobs.start(lambda j: fn(pm, j), ok, self.fail, job=j)
        return None

    @staticmethod
    def picked(t) -> list[str]:
        return [i.text(0) for i in t.selectedItems()]

    def search(self) -> None:
        q = self.q.text().strip()
        if not q:
            return

        def done(rs) -> None:
            self.found.clear()
            for r in rs[:500]:
                self.found.addTopLevelItem(QTreeWidgetItem([r.name, "installed" if r.installed else "", r.description]))
            self.say(f"{len(rs)} found.")

        def fn(pm, j):
            if re.search(r"\.\w{2,4}$", q):
                have = set(pm.installed())
                from ..texenv.packages import PackageInfo

                return [PackageInfo(p, p in have, "", f"contains {f}") for f, p in pm.provider_of([q]).items()]
            return pm.search(q)

        self.run("Searching", fn, done)

    def install(self) -> None:
        if ns := self.picked(self.found):
            self.run("Installing " + ", ".join(ns), lambda pm, j: pm.install(ns, j.text.emit, j.token), lambda r: self.say("Installed: " + ", ".join(r) if r else "Nothing new was installed."), True)

    def missing(self) -> None:
        ns = [self.proj.topLevelItem(i).text(0) + ".sty" for i in range(self.proj.topLevelItemCount()) if not self.proj.topLevelItem(i).data(0, ROLE)]
        if not ns:
            return self.say("All packages are installed.")
        return self.run("Installing", lambda pm, j: pm.install_for_files(ns, j.text.emit, j.token), lambda r: self.say("Installed: " + ", ".join(r) if r else "No package with these files was found."), True)

    def lock(self) -> None:
        from ..texenv.packages import lock

        p = self.w.project
        ns = [self.proj.topLevelItem(i).text(0) for i in range(self.proj.topLevelItemCount())]

        def done(d: dict) -> None:
            p.config.pinned_packages = d
            p.config.save(p.root)
            self.refresh()
            self.say(f"The versions of {len(d)} packages are recorded in the project. This list shows when one of them changes.")

        self.run("Reading versions", lambda pm, j: lock(pm.dist, ns), done)

    def updates(self) -> None:
        def done(rs) -> None:
            self.up.clear()
            for r in rs:
                self.up.addTopLevelItem(QTreeWidgetItem(list(r)))
            self.say(f"{len(rs)} updates.")

        self.run("Looking for updates", lambda pm, j: pm.updates(), done)

    def update_(self, every: bool) -> None:
        ns = None if every else self.picked(self.up)
        if every or ns:
            self.run("Updating", lambda pm, j: pm.update(ns, j.text.emit, j.token), lambda _: self.updates(), True)

    def backups(self) -> None:
        def done(d: dict) -> None:
            self.back.clear()
            for n, vs in sorted(d.items()):
                for v in vs:
                    self.back.addTopLevelItem(QTreeWidgetItem([n, v]))
            self.say(f"{len(d)} packages have saved versions." if d else "No saved versions. They are kept from the first update on.")

        self.run("Reading saved versions", lambda pm, j: pm.backups(), done)

    def rollback(self) -> None:
        if i := self.back.currentItem():
            n, r = i.text(0), re.sub(r"\D.*", "", i.text(1))
            self.run(f"Restoring {n}", lambda pm, j: pm.rollback(n, r, j.text.emit), lambda _: None, True)

    def installed(self) -> None:
        def done(d: dict) -> None:
            self.have.clear()
            self.have.addTopLevelItems([QTreeWidgetItem([n, str(r)]) for n, r in sorted(d.items())])
            self._hide()
            self.say(f"{len(d)} packages.")

        self.run("Listing packages", lambda pm, j: pm.installed(), done)

    def _hide(self, *_) -> None:
        s = self.hq.text().lower()
        for i in range(self.have.topLevelItemCount()):
            self.have.topLevelItem(i).setHidden(s not in self.have.topLevelItem(i).text(0).lower())

    def remove(self) -> None:
        ns = self.picked(self.have)
        if ns and ask(self, "Remove packages", f"Remove {', '.join(ns[:10])}?", "Remove"):
            self.run("Removing", lambda pm, j: [pm.remove(n, j.text.emit) for n in ns], lambda _: self.installed(), True)


# -- settings ----------------------------------------------------------------------------
class SettingsDialog(QDialog):
    def __init__(self, w, page: str = ""):
        super().__init__(w)
        self.w, self.s = w, w.settings
        self.setWindowTitle("Settings")
        self.resize(720, 600)
        v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        s = self.s
        self.get: dict[str, object] = {}

        def form(title: str) -> QFormLayout:
            x = QWidget()
            f = QFormLayout(x)
            f.setVerticalSpacing(8)
            self.tabs.addTab(x, title)
            return f

        def check(f, key: str, text: str) -> None:
            c = QCheckBox(text)
            c.setChecked(bool(s.get(key)))
            f.addRow("", c)
            self.get[key] = c.isChecked

        def spin(f, key: str, text: str, lo: float, hi: float, suffix: str = "", step: float = 1) -> None:
            c = QDoubleSpinBox() if isinstance(step, float) else QSpinBox()
            if isinstance(c, QDoubleSpinBox):
                c.setDecimals(1)
            c.setRange(lo, hi)
            c.setSingleStep(step)
            c.setValue(s.get(key))
            c.setSuffix(suffix)
            f.addRow(text, c)
            self.get[key] = c.value

        def line(f, key: str, text: str, hint: str = "") -> QLineEdit:
            c = QLineEdit(str(s.get(key)))
            c.setPlaceholderText(hint)
            f.addRow(text, c)
            self.get[key] = lambda: c.text().strip()
            return c

        def pick(f, key: str, text: str, items) -> QComboBox:
            c = combo(items, s.get(key))
            f.addRow(text, c)
            self.get[key] = c.currentData
            return c

        f = form("General")
        pick(f, "theme", "Theme", [("Light", "light"), ("Dark", "dark")])
        line(f, "author", "Your name", "For comments and new manuscripts")
        check(f, "autosave.on", "Save files automatically")
        spin(f, "autosave.seconds", "Keep a recovery copy every", 5, 600, " s")
        spin(f, "snapshot.minutes", "Save a version every", 1, 240, " min")
        check(f, "updates.check", "Look for a new version of LaTeX Journal Editor when it starts (asks GitHub)")
        line(f, "crossref.mailto", "E-mail for Crossref", "Optional. Sent with lookups; gives faster answers")
        f = form("Editor")
        fc = QFontComboBox()
        fc.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        fc.setCurrentFont(theme.mono(11, s.get("editor.font")))
        f.addRow("Source font", fc)
        self.get["editor.font"] = lambda: fc.currentFont().family()
        spin(f, "editor.font_size", "Source text size", 6, 36, " pt")
        spin(f, "visual.font_size", "Visual text size", 8, 28, " pt", 0.5)
        spin(f, "editor.tab_width", "Indent", 1, 8, " spaces")
        for k, t in (("editor.wrap", "Wrap long lines"), ("editor.autoclose", "Close braces and environments automatically"), ("editor.current_line", "Mark the current line")):
            check(f, k, t)
        f = form("LaTeX")
        self.dist = combo([("Automatic (private first)", "auto"), ("LaTeX Journal Editor's own", "private"), ("The one installed on this computer", "system")] + ([(str(s.get("tex.distribution")), s.get("tex.distribution"))] if "\\" in str(s.get("tex.distribution")) or "/" in str(s.get("tex.distribution")) else []), s.get("tex.distribution"))
        f.addRow("Installation", self.dist)
        self.get["tex.distribution"] = self.dist.currentData
        b = QPushButton("Use another folder...")
        b.clicked.connect(self._dist)
        f.addRow("", b)
        pick(f, "tex.install_missing", "Missing packages", [("Ask before installing", "ask"), ("Install automatically", "always"), ("Never install", "never")])
        line(f, "tex.repository", "Package server")
        check(f, "build.auto", "Build again after each change")
        spin(f, "build.auto_delay_ms", "Wait after the last change", 300, 20000, " ms")
        spin(f, "build.timeout", "Stop a build after", 10, 3600, " s")
        spin(f, "build.max_passes", "Passes at most", 1, 10)
        spin(f, "build.memory_mb", "Memory at most", 512, 65536, " MB")
        f = form("Assistant")
        f.addRow(note("The assistant is optional. It sends text only when you ask it to and shows you the text first."))
        self.prov = pick(f, "ai.provider", "Service", [("Off", "off"), ("Claude (Anthropic)", "claude"), ("Local or other server (OpenAI format, for example Ollama)", "compatible")])
        self.model = combo([], editable=True)
        self.model.setMinimumWidth(300)
        f.addRow("Model", self.model)
        self.get["ai.model"] = lambda: self.model.currentText().strip()
        self.url = line(f, "ai.base_url", "Server address", providers.OLLAMA)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Access key", self.key)
        self.kinfo = note("")
        f.addRow("", self.kinfo)
        b = QPushButton("List the models of the server")
        b.clicked.connect(self._models)
        f.addRow("", b)
        self.lister = b
        self.prov.currentIndexChanged.connect(self._ai)
        self._ai()
        self.model.setEditText(s.get("ai.model") or self.model.currentText())
        x = QWidget()
        q = QVBoxLayout(x)
        e = QLineEdit()
        e.setPlaceholderText("Search commands")
        q.addWidget(e)
        self.keys = QTableWidget(len(w.cmd.all), 2)
        self.keys.setHorizontalHeaderLabels(["Command", "Shortcut"])
        self.keys.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.keys.setColumnWidth(1, 220)
        self.keys.verticalHeader().hide()
        self.kw: dict[str, QKeySequenceEdit] = {}
        for i, c in enumerate(w.cmd.all.values()):
            it = QTableWidgetItem(c.title)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.keys.setItem(i, 0, it)
            k = QKeySequenceEdit(QKeySequence(w.cmd.keys(c).split("|")[0]))
            k.setClearButtonEnabled(True)
            self.keys.setCellWidget(i, 1, k)
            self.kw[c.id] = k
        e.textChanged.connect(lambda t: [self.keys.setRowHidden(i, t.lower() not in self.keys.item(i, 0).text().lower()) for i in range(self.keys.rowCount())])
        q.addWidget(self.keys)
        self.tabs.addTab(x, "Shortcuts")
        self.msg = note("", "warn")
        v.addWidget(self.msg)
        buttons(self, "Save")
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == page:
                self.tabs.setCurrentIndex(i)

    def _dist(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Folder with pdflatex.exe")
        if d:
            if not tx.detect(d):
                self.msg.setText(f"No LaTeX programs were found in {d}.")
                return
            self.dist.addItem(d, d)
            self.dist.setCurrentIndex(self.dist.count() - 1)

    def _ai(self, *_) -> None:
        p = self.prov.currentData()
        for x in (self.model, self.key):
            x.setEnabled(p != "off")
        self.url.setEnabled(p == "compatible")
        self.lister.setEnabled(p == "compatible")
        self.model.clear()
        if p == "claude":
            self.model.addItems(providers.CLAUDE_MODELS)
        have = p != "off" and bool(providers.get_key(p))
        self.key.setPlaceholderText("A key is stored. Type to replace it." if have else "")
        self.kinfo.setText({"claude": "Create a key in the Claude Console, or leave this empty if you signed in with the ant command. The key is kept in the Windows Credential Manager.", "compatible": "Local servers need no key."}.get(p, ""))

    def _models(self) -> None:
        c = providers.Compatible(self.url.text().strip() or providers.OLLAMA, "", self.key.text() or providers.get_key("compatible"))
        jobs.start(lambda j: c.models(), lambda ms: (self.model.clear(), self.model.addItems(ms), self.msg.setText("" if ms else "The server has no models.")), lambda m, d: self.msg.setText(m))

    def accept(self) -> None:
        for id, k in self.kw.items():
            c = self.w.cmd.all[id]
            old = self.w.cmd.keys(c)
            new = k.keySequence().toString()
            if new != QKeySequence(old.split("|")[0]).toString():
                if clash := self.w.cmd.set_keys(id, new):
                    self.msg.setText(f"{new} already belongs to {clash}.")
                    self.tabs.setCurrentIndex(self.tabs.count() - 1)
                    return
        self.s.set("shortcuts", self.w.cmd.custom)
        if self.key.text():
            try:
                providers.set_key(self.prov.currentData(), self.key.text().strip())
            except Exception as e:
                self.msg.setText(f"The key could not be stored: {e}")
                return
        for k, g in self.get.items():
            self.s.set(k, g())
        super().accept()


# -- projects ----------------------------------------------------------------------------
class NewProject(QDialog):
    def __init__(self, parent, settings, template: str = ""):
        super().__init__(parent)
        self.setWindowTitle("New manuscript")
        self.setMinimumWidth(620)
        v = QVBoxLayout(self)
        g = QGridLayout()
        v.addLayout(g)
        self.name = QLineEdit("my-article")
        self.dir = QLineEdit(str(Path.home() / "Documents"))
        b = QPushButton("Folder...")
        b.clicked.connect(lambda: (d := QFileDialog.getExistingDirectory(self, "Folder", self.dir.text())) and self.dir.setText(d))
        lib = Library()
        items = []
        for e in CATALOG:
            if e.skeleton or lib.latest(e.id):
                items.append((e.name, e.id))
        items += [(f"{s.name} (own template)", s.id) for s in lib.stored() if s.id not in BY_ID]
        self.tpl = combo(items, template or "arxiv")
        self.kind = combo([("Starter layout with empty sections", "starter"), ("The sample file of the official template", "official")])
        self.title = QLineEdit()
        self.author = QLineEdit(settings.get("author"))
        for i, (t, x) in enumerate((("Name", self.name), ("Save in", self.dir), ("Journal", self.tpl), ("Start with", self.kind), ("Title", self.title), ("Author", self.author))):
            g.addWidget(QLabel(t), i, 0)
            g.addWidget(x, i, 1)
        g.addWidget(b, 1, 2)
        self.msg = note("", "warn")
        v.addWidget(self.msg)
        buttons(self, "Create")
        self.tpl.currentIndexChanged.connect(self._kind)
        self._kind()
        self.root: Path | None = None

    def _kind(self, *_) -> None:
        id = self.tpl.currentData()
        e, s = BY_ID.get(id), Library().latest(id)
        m = self.kind.model()
        m.item(0).setEnabled(bool(e and e.skeleton))
        m.item(1).setEnabled(bool(s))
        self.kind.setCurrentIndex(0 if e and e.skeleton else 1)

    def accept(self) -> None:
        n = self.name.text().strip()
        if not n or re.search(r'[<>:"|?*\\/]', n):
            return self.msg.setText("Give the project a name without special characters.")
        r = Path(self.dir.text().strip()) / n
        if r.exists() and any(r.iterdir()):
            return self.msg.setText(f"{r} already exists and is not empty.")
        id = self.tpl.currentData()
        try:
            create(r, id, self.kind.currentData() == "official", self.title.text().strip(), self.author.text().strip())
        except (OSError, ValueError) as e:
            return self.msg.setText(str(e))
        self.root = r
        super().accept()
        return None


def create(root: Path, id: str, official: bool, title: str = "", author: str = "") -> Path:
    """A new project folder from a template. Title and author replace the template's own only in a starter layout."""
    import shutil

    from ..project.model import Project, ProjectConfig
    from ..tables.model import escape
    from ..templates.library import starter

    lib = Library()
    root = Path(root)
    if official or not (id in BY_ID and BY_ID[id].skeleton):
        d, sample = lib.directory(id)
        shutil.copytree(d, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.aux", "*.log", "_build", ".galley"))
    else:
        root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(starter(BY_ID[id]) / "main.tex", root / "main.tex")
        sample = "main.tex"
        from ..latex.parser import parse

        t = read_text(root / "main.tex")
        if title and (m := parse(t).macro("title")) and m.mand:
            g = m.mand[-1]
            t = t[: g.inner_start] + escape(title) + t[g.inner_end :]
        if author:
            t = t.replace("Author Name", escape(author)).replace("First Author", escape(author)).replace("First~Author", escape(author).replace(" ", "~"))
        write_atomic(root / "main.tex", t.encode())
        # The official class travels with the project when it is stored
        if s := lib.latest(id):
            for f in s.path.rglob("*"):
                if f.suffix.lower() in (".cls", ".bst", ".clo") and not (root / f.name).exists():
                    shutil.copy2(f, root / f.name)
        if not (root / "references.bib").exists() and re.search(r"\\bibliography\{references\}", t):
            write_atomic(root / "references.bib", b"")
    cfg = ProjectConfig.load(root)
    cfg.journal = id
    if sample and (root / sample).is_file():
        cfg.main = sample
    cfg.save(root)
    return Project(root).root


__all__ = ["Bibliography", "NewProject", "Packages", "QApplication", "QMessageBox", "SettingsDialog", "Templates", "TexSetup", "archive", "create"]
