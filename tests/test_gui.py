"""Drives the real window. Dialogs are answered by the test instead of a person."""

import os
import re
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from latexjournaleditor.core.settings import Settings
from latexjournaleditor.ui import dialogs, theme
from latexjournaleditor.ui.window import Window

ROOT = Path(__file__).parents[1]


def run(w, id):
    spin(sec=0.35)
    assert w.cmd[id].isEnabled(), id
    w.cmd[id].trigger()


def spin(until=lambda: False, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        QApplication.processEvents()
        if until():
            return True
        time.sleep(0.004)
    return False


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("LJE_HOME", str(tmp_path / "home"))
    theme.apply(qapp, "light")
    shutil.copytree(ROOT / "samples/ieee-journal", tmp_path / "p", ignore=shutil.ignore_patterns("_build", ".galley"))
    w = Window(Settings(tmp_path / "s.json"))
    w.resize(1500, 900)
    w.show()
    w.open_project(tmp_path / "p")
    spin(sec=0.2)
    yield w
    for i in range(w.tabs.count()):
        w.tabs.widget(i).buf.doc.setModified(False)
    w.close()


@pytest.fixture
def answers(monkeypatch):
    """Every dialog gets the given result and is recorded."""
    seen = []

    class A:
        ok = False
        act = staticmethod(lambda d: None)
        text = "x"

    def run(d):
        seen.append(type(d).__name__ + ":" + d.windowTitle())
        A.act(d)
        if A.ok:
            d.accept()
            return d.result()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", run)
    monkeypatch.setattr(QMessageBox, "exec", lambda d: seen.append("box:" + d.text()) or 0)
    for n in ("getOpenFileName", "getSaveFileName"):
        monkeypatch.setattr(QFileDialog, n, staticmethod(lambda *a, **k: ("", "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([], "")))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    for n in ("getText", "getMultiLineText", "getItem", "getInt"):
        monkeypatch.setattr(QInputDialog, n, staticmethod(lambda *a, n=n, **k: (1 if n == "getInt" else A.text, A.ok)))
    monkeypatch.setattr(QMessageBox, "about", staticmethod(lambda *a: seen.append("about")))
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", staticmethod(lambda u: seen.append("url")))
    A.seen = seen
    return A


FIND = "A step that is too large"


def body(w, find=FIND):
    """Selects a phrase and lets the ribbon follow the cursor."""
    t = w.tab()
    i = t.text().index(find)
    t.goto(i, i + len(find))
    spin(sec=0.35)
    return t, i


SKIP = {"quit", "update", "close_project"}


@pytest.mark.parametrize("mode", ["source", "visual", "hybrid"])
@pytest.mark.parametrize("accept", [False, True])
def test_every_command_runs(win, answers, mode, accept, qtbot, monkeypatch):
    """No command raises, in any mode, whether its dialog is cancelled or accepted."""
    monkeypatch.setattr("latexjournaleditor.ui.managers.provision.install", lambda *a, **k: None)
    monkeypatch.setattr("PySide6.QtCore.QFile.moveToTrash", staticmethod(lambda *a: True))
    answers.ok = accept
    win.dist = None if accept else win.dist
    failed = []
    start = win.tab().text()
    with qtbot.capture_exceptions() as ex:
        for id, c in list(win.cmd.all.items())[slice(*map(int, os.environ.get("LJE_CMDS", "0:9999").split(":")))]:
            if id in SKIP:
                continue
            if win.tab() is None:
                win.open_file(win.project.main)
            t = win.open_file(win.project.main)
            if FIND not in t.text():  # an earlier command replaced it
                t.buf.doc.setPlainText(start)
            win.mode(mode)
            body(win)
            spin(sec=0.03)
            c.action.trigger()
            spin(sec=0.05)
            if ex:
                failed.append((id, [str(e[1]) for e in ex]))
                ex.clear()
            if id in ("full", "focus"):
                c.action.trigger()
            for d in list(win.windows.values()):
                d.close()
    assert not failed, failed


def test_visual_typing_and_undo(win):
    t = win.tab()
    before = t.text()
    win.mode("visual")
    i = before.index("A step that is too large")
    t.goto(i)
    QTest.keyClicks(t.vis, "50% more & ")
    assert "50\\% more \\& A step that is too large" in t.text()
    for _ in range(40):
        if t.text() == before:
            break
        win.undo()
    assert t.text() == before


@pytest.mark.parametrize("mode", ["source", "visual", "hybrid"])
def test_format_buttons(win, mode):
    win.mode(mode)
    t, i = body(win, "communication")
    run(win, "bold")
    assert "\\textbf{communication}" in t.text()
    assert t.text()[slice(*t.selection())] == "communication"
    spin(sec=0.3)
    assert win.cmd["bold"].isChecked()
    run(win, "bold")
    assert "\\textbf{communication}" not in t.text()


def test_packages_of_an_included_file_go_to_the_main_file(win):
    t = win.open_file(win.project.root / "sections/method.tex")
    s = t.text()
    i = s.index("observe") if "observe" in s else 40
    t.goto(i, i + 4)
    run(win, "strike")
    assert "\\sout{" in t.text()
    assert "{ulem}" in win.project.text(win.project.main)
    assert "ulem" not in t.text()


def test_equation_dialog_edits_in_place(win, answers):
    t = win.open_file(win.project.root / "sections/method.tex")
    from latexjournaleditor.latex.parser import Env

    e = next(n for n in win.doc().walk() if isinstance(n, Env) and n.name in ("equation", "align"))
    t.goto(e.body_start + 1)

    def act(d):
        d.math.type("Q")

    answers.ok, answers.act = True, act
    before = t.text()
    run(win, "equation")
    after = t.text()
    assert "EquationDialog:Equation" in answers.seen
    assert after != before and "Q" in after
    assert before[: e.start] == after[: e.start] and before[e.end :] == after[len(after) - (len(before) - e.end) :]
    win.undo()
    assert t.text() == before


def test_new_equation_table_figure(win, answers):
    t = win.tab()
    answers.ok = True
    at = t.text().index("\\section{Conclusion}")
    t.goto(at)
    answers.act = lambda d: (d.math.type("a"), d.math.type("="), d.math.type("b"))
    run(win, "equation")
    assert "\\begin{equation}" in t.text()
    t.goto(t.text().index("\\section{Conclusion}"))
    answers.act = lambda d: (d.grid.item(0, 0).setText("a & 5%"), d.caption.setText("Cap"), d._meta())
    n = t.text().count("\\begin{table}")
    run(win, "table")
    assert t.text().count("\\begin{table}") == n + 1 and "a \\& 5\\%" in t.text() and "\\caption{Cap}" in t.text()
    t.goto(t.text().index("\\section{Conclusion}"))
    answers.act = lambda d: d.caption.setText("Two maps")
    r = win.project.root / "figures"
    win.figure_dialog([r / "map_fixed.png", r / "map_adaptive.png"])
    assert "\\subfloat" in t.text() and "figures/map_fixed.png" in t.text() and "\\caption{Two maps}" in t.text()


def test_table_and_figure_at_the_cursor(win, answers):
    f = next(f for f in win.project.tex_files() if "\\begin{table" in win.project.text(f))
    t = win.open_file(f)
    before = t.text()
    t.goto(before.index("\\toprule") if "\\toprule" in before else before.index("\\begin{tabular") + 5)
    answers.ok = True
    run(win, "edit_here")
    assert t.text() == before, "opening and closing the editor must not change the table"
    k = before.index("\\begin{figure")
    t.goto(before.index("\\caption", k) + 3)
    answers.act = lambda d: d.w["label"].setText("fig:new")
    run(win, "edit_here")
    assert "\\label{fig:new}" in t.text()


def test_cite_and_reference(win, answers):
    t, i = body(win, "Future work")
    t.goto(i)
    answers.ok = True
    run(win, "cite")
    assert "\\cite{" in t.text()[i - 3 : i + 40]
    t.goto(t.text().index("Future work"))
    run(win, "xref")
    assert "ref{" in t.text()[i - 3 : i + 90]


def test_comment_and_track_changes(win, answers):
    t, i = body(win, "communication")
    answers.ok, answers.text = True, "Check this"
    run(win, "comment")
    assert win.review.comments[0].quote == "communication"
    spin(sec=0.1)
    assert any(m[2] == "comment" for m in t.code.marks)
    win.review_panel.track.setChecked(True)
    before = t.text()
    t.goto(i, i + 5)
    win.insert_text("NEW ")
    spin(sec=0.7)
    assert any(m[2] == "change" for m in t.code.marks)
    win.show_dock("review")
    win.review_panel.refresh()
    assert win.review_panel.h.topLevelItemCount() >= 1
    win.review_panel._all(False)
    assert t.text() == before


def test_history_restore(win, monkeypatch, answers):
    monkeypatch.setattr("latexjournaleditor.ui.panels.ask", lambda *a, **k: True)
    win.history.take("first", "manual")
    t = win.tab()
    before = t.text()
    t.goto(before.index("Future work"))
    win.insert_text("ZZZ")
    win.save_all()
    win.show_dock("history")
    p = win.history_panel
    p.refresh()
    p.t.setCurrentItem(next(p.t.topLevelItem(i) for i in range(p.t.topLevelItemCount()) if p.t.topLevelItem(i).text(0) == "first"))
    assert p.f.topLevelItem(0).text(0) == "main.tex"
    p.restore_file()
    assert t.text() == before and not t.buf.dirty


def test_recovery_after_a_crash(win, tmp_path, qapp):
    t = win.tab()
    t.goto(0)
    win.insert_text("% unsaved\n")
    win._recover()
    text = t.text()
    w2 = Window(Settings(tmp_path / "s2.json"))
    w2._startup()
    assert "Unsaved text" in w2.notice.t.text()
    w2._recover_files(w2.recovery.pending())
    assert w2.tab().text() == text and w2.tab().buf.dirty
    w2.tab().buf.doc.setModified(False)
    w2.close()


def test_file_changed_outside(win):
    t = win.tab()
    p = t.path
    p.write_text(p.read_text("utf-8").replace("Future work", "Later work"), "utf-8", newline="\n")
    assert spin(lambda: "Later work" in t.text(), 4)
    t.goto(0)
    win.insert_text("% mine\n")
    p.write_text("other", "utf-8")
    assert spin(lambda: "unsaved changes" in win.notice.t.text(), 4)
    assert "% mine" in t.text()


def test_search_replace_in_files(win, monkeypatch):
    monkeypatch.setattr("latexjournaleditor.ui.panels.ask", lambda *a, **k: True)
    s = win.search
    s.what.setText(r"gradient(s?)")
    s.rx.setChecked(True)
    s.repl.setText(r"slope\1")
    s.search()
    n = sum(s.t.topLevelItem(i).childCount() for i in range(s.t.topLevelItemCount()))
    assert n > 3
    s.replace()
    assert "slope" in win.project.text(win.project.main)
    s.search()
    assert s.t.topLevelItemCount() == 0


def test_workspaces_and_focus_mode(win):
    for n in win.BUILTIN:
        win.workspace(n)
        spin(sec=0.05)
        assert {k for k, d in win.docks.items() if not d.isHidden()} == set(win.BUILTIN[n])
    win.workspace("Writing")
    win.focus_mode()
    assert all(d.isHidden() for d in win.docks.values())
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.docks["explorer"].isHidden() and not win.isFullScreen()


def test_bibliography_window(win, monkeypatch, answers):
    from latexjournaleditor.ui.managers import Bibliography

    monkeypatch.setattr("latexjournaleditor.ui.managers.ask", lambda *a, **k: True)
    b = Bibliography(win)
    n = len(b.bib.entries)
    assert n and b.t.rowCount() == n
    b.append("@article{new1, author={A. Bee}, title={T}, journal={J}, year={2020}, doi={10.1/x}}")
    assert len(b.bib.entries) == n + 1
    b.append("@article{other, author={A. Bee}, title={T}, journal={J}, year={2020}, doi={10.1/X}}")
    assert len(b.bib.entries) == n + 1, "the same DOI is not added twice"
    b.show_.setCurrentIndex(2)
    assert "new1" in [b.t.item(i, 0).text() for i in range(b.t.rowCount())]
    b.prune()
    assert "new1" not in {e.key for e in b.bib.entries}
    b.show_.setCurrentIndex(0)
    k = next(e.key for e in b.bib.entries if e.key in b.cited)
    b.t.selectRow(next(i for i in range(b.t.rowCount()) if b.t.item(i, 0).text() == k))
    b.key.setText("renamed2020")
    b.save()
    assert "renamed2020" in "".join(win.project.text(f) for f in win.project.tex_files())
    b.close()


def test_new_project_opens(win, tmp_path, answers):
    from latexjournaleditor.ui.managers import create

    for id in ("ieee-trans", "elsarticle-num", "llncs", "acmart", "aps", "oup", "arxiv", "cas-dc"):
        r = create(tmp_path / id, id, False, "Heat & light", "Ada Author")
        t = (r / "main.tex").read_text("utf-8")
        assert "Heat \\& light" in t, id
        assert "Ada" in t, id
    assert win.open_project(tmp_path / "ieee-trans")
    assert win.project.config.journal == "ieee-trans"


def test_settings_dialog_saves(win, monkeypatch):
    from latexjournaleditor.ui.managers import SettingsDialog

    d = SettingsDialog(win)
    from PySide6.QtGui import QKeySequence

    d.kw["bold"].setKeySequence(QKeySequence("Ctrl+Alt+B"))
    d.accept()
    assert win.cmd["bold"].shortcuts()[0].toString() == "Ctrl+Alt+B"
    assert Settings(win.settings.path).get("shortcuts") == {"bold": "Ctrl+Alt+B"}
    d = SettingsDialog(win)
    d.kw["italic"].setKeySequence(QKeySequence("Ctrl+Alt+B"))
    d.accept()
    assert "already belongs to Bold" in d.msg.text()


def test_shortcuts_are_unique(win):
    seen = {}
    for c in win.cmd.all.values():
        for k in c.action.shortcuts():
            assert k.toString() not in seen, (c.id, seen[k.toString()])
            seen[k.toString()] = c.id


def test_assistant_asks_before_sending(win, monkeypatch, answers):
    from latexjournaleditor.ai import assist

    sent = []

    class Remote:
        destination = "Example (outside)"
        remote = True

    monkeypatch.setattr("latexjournaleditor.ui.panels.providers.from_settings", lambda s: Remote())
    monkeypatch.setattr(assist, "run", lambda *a, **k: sent.append(a) or pytest.fail("sent"))
    body(win, "communication")
    win.ai.refresh()
    win.ai.prepare()
    assert any("Send text" in s for s in answers.seen) and not sent


@pytest.mark.parametrize("closed", [False, True])
def test_no_question_after_the_window_closed(win, monkeypatch, closed):
    """A build that is still running when the window closes must not ask for packages: nobody can answer."""
    from latexjournaleditor.ui import jobs

    asked, got = [], []
    monkeypatch.setattr("latexjournaleditor.ui.window.PackageManager", lambda *a: type("PM", (), {"provider_of": lambda s, f: {"x.sty": "x"}, "install": lambda s, n, line: n})())
    monkeypatch.setattr("latexjournaleditor.ui.window.ask", lambda *a: asked.append(a) or True)
    win.settings.set("tex.install_missing", "ask")
    fn = win._on_missing(type("D", (), {"private": True, "name": "", "bindir": ""})(), lambda s: None)
    if closed:
        win.close()
    jobs.start(lambda j: fn(["x.sty"]), got.append)
    assert spin(lambda: got, 10)
    assert (len(asked), got) == ((0, [[]]) if closed else (1, [["x"]]))


@pytest.mark.parametrize("leave", ["finish", "close while it runs"])
def test_conversion_assistant(win, tmp_path, leave):
    """From the first page to the converted project. No copy of the manuscript stays in the program's own folder."""
    win.dist = None  # the build is tested elsewhere
    win.convert("elsarticle-num")
    d = win.windows["convert"]
    d.dist = None
    d.out.setText(str(tmp_path / "converted"))
    work = tmp_path / "home" / "conversions"
    d._next()
    assert spin(lambda: d.stack.currentIndex() == 1, 60), d.msg.text()
    assert list(work.iterdir())
    out = Path(d.out.text())
    d._next()
    if leave == "finish":
        assert spin(lambda: d.stack.currentIndex() == 3, 60), d.msg.text()
        assert d.result_.integrity.ok and (out / "main.tex").is_file()
        d._next()
        assert spin(lambda: win.project.root == out.resolve(), 10)
    else:
        d.close()
    assert spin(lambda: not list(work.iterdir()), 60)
    assert not d.isVisible()


def test_dark_theme_and_close(win):
    run(win, "dark")
    spin(sec=0.1)
    assert theme.name == "dark"
    run(win, "dark")
    assert dialogs.Palette().count() == 1 + len(dialogs.S.CATEGORIES)


@pytest.mark.parametrize("seed", [1, 2])
def test_random_visual_edits_keep_the_document_whole(win, seed):
    import random

    rnd = random.Random(seed)
    win.mode("visual")
    t = win.tab()
    start = t.text()
    lo = start.index("\\section{Introduction}")
    added = {"textbf", "textit", "textsuperscript", "sout", "textsc", "usepackage", "PassOptionsToPackage"}

    def names(s):
        return {m[1] for m in re.finditer(r"\\([A-Za-z]+)", s)} - added

    known = names(start)
    for n in range(120):
        s = t.text()
        i = rnd.randrange(lo, s.index("\\bibliography{") if "\\bibliography{" in s else lo + 200)
        t.goto(i, i + rnd.randrange(0, 40))
        QApplication.processEvents()
        what = rnd.choice(["bold", "italic", "super", "strike", "smallcaps", "type", "undo"])
        if what == "type":
            t.vis.type("ab c")
        elif what == "undo":
            win.undo()
        else:
            win.cmd[what].setEnabled(True)
            win.cmd[what].trigger()
        assert win.project.text(t.path) == t.text(), (n, what)
        assert win.doc().document is not None and t.text().count("\\end{document}") == 1, (n, what)
        assert names(t.text()) <= known, (n, what, names(t.text()) - known)
        assert 0 <= t.selection()[0] <= t.selection()[1] <= len(t.text()), (n, what)
