"""Times the parts that a person waits for. Usage: python scripts/benchmark.py [paragraph copies]"""

import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"))
ROOT = Path(__file__).parents[1]


def clock(name, f, n=3):
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        r = f()
        ts.append((time.perf_counter() - t) * 1000)
    print(f"{name:52}{statistics.median(ts):9.1f} ms")
    return r


def main() -> None:
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QApplication

    from latexjournaleditor.build.engine import Builder
    from latexjournaleditor.convert.engine import Converter
    from latexjournaleditor.core.settings import Settings
    from latexjournaleditor.latex.lint import bib_keys, check_file
    from latexjournaleditor.latex.parser import parse
    from latexjournaleditor.project.archive import import_any
    from latexjournaleditor.project.model import Project
    from latexjournaleditor.templates.library import Library
    from latexjournaleditor.texenv.detect import detect
    from latexjournaleditor.ui.window import Window

    copies = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    tmp = Path(tempfile.mkdtemp(prefix="lje-bench-"))
    app = QApplication([])
    root = import_any(ROOT / "samples/elsevier-article", tmp / "p")
    m = root / "manuscript.tex"
    s = m.read_text("utf-8")
    i, j = s.index("\\section{Model}"), s.index("\\section{Conclusions}")
    parts = [s[i:j].replace("\\label{", f"\\label{{c{k}-").replace("\\ref{", f"\\ref{{c{k}-").replace("\\eqref{", f"\\eqref{{c{k}-") for k in range(copies)]
    big = s[:i] + s[i:j] + "".join(parts) + s[j:]
    m.write_text(big, "utf-8")
    print(f"Document: {len(big) >> 10} KB, {big.count(chr(10))} lines, {big.count('begin{table')} tables, {big.count('begin{figure}')} figures\n")

    clock("Parse the whole document", lambda: parse(big))
    p = Project(root)
    clock("Check the project (labels, citations, files)", lambda: check_file(Project(root), p.main, None, bib_keys(p)))
    w = Window(Settings(tmp / "s.json"))
    w.resize(1500, 900)
    w.show()
    clock("Open the project in the window", lambda: (w.open_project(root), app.processEvents()), 1)

    t = w.tab()

    def typing(ed, n=40):
        ts = []
        for k in range(n):
            a = time.perf_counter()
            ed.textCursor().insertText("x") if k % 2 else ed.textCursor().insertText(" ")
            app.processEvents()
            ts.append((time.perf_counter() - a) * 1000)
        return sorted(ts)

    c = t.code.textCursor()
    c.setPosition(big.index("The flux through", len(big) // 2))
    t.code.setTextCursor(c)
    ts = typing(t.code)
    print(f"{'One key in the source view (median / worst)':52}{ts[len(ts) // 2]:9.1f} ms / {ts[-1]:.1f} ms")
    clock("Switch to the visual view", lambda: (w.mode("source"), app.processEvents(), w.mode("visual"), app.processEvents()), 1)
    v = t.vis
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    v.setTextCursor(v.document().find("The flux through", v.document().characterCount() // 2) or QTextCursor(v.document()))
    ts = []
    for _ in range(20):
        a = time.perf_counter()
        QTest.keyClicks(v, "a", Qt.KeyboardModifier.NoModifier)
        app.processEvents()
        ts.append((time.perf_counter() - a) * 1000)
    ts.sort()
    print(f"{'One key in the visual view (median / worst)':52}{ts[10]:9.1f} ms / {ts[-1]:.1f} ms")
    if d := detect():
        clock("Build: first", lambda: Builder(Project(root), d).build(force=True), 1)
        clock("Build: nothing changed", lambda: Builder(Project(root), d).build())
    tpl, smp = Library().directory("ieee-trans")

    def conv():
        x = Converter(root, tpl, None, sample=smp or None)
        x.analyse()
        r = x.convert(Path(tempfile.mkdtemp(dir=tmp)), build=False)
        assert r.integrity.ok
        x.cleanup()

    clock("Convert to IEEE and check the content (no build)", conv, 1)
    for b in getattr(w, "bufs", {}).values() if isinstance(getattr(w, "bufs", None), dict) else []:
        b.doc.setModified(False)
    from latexjournaleditor.app import shutdown

    app.closeAllWindows = lambda: None
    shutdown(app)
    shutil.rmtree(tmp, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
