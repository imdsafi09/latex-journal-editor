"""Real compilation: engines, bibliographies, indexes, errors, the cache and SyncTeX."""

import re

import pytest

from latexjournaleditor.build.engine import Builder
from latexjournaleditor.build.synctex import SyncTeX
from latexjournaleditor.core import process
from latexjournaleditor.project.archive import import_any
from latexjournaleditor.project.model import Project

DOC = "\\documentclass{article}\n%s\n\\begin{document}\n%s\n\\end{document}\n"


def make(d, pre, body, **files):
    d.mkdir(exist_ok=True)
    (d / "main.tex").write_text(DOC % (pre, body), "utf-8")
    for n, t in files.items():
        (d / n.replace("_", ".")).write_text(t, "utf-8")
    return Project(d)


def test_engine_is_chosen_from_the_source(tmp_path, dist):
    r = Builder(make(tmp_path / "x", "\\usepackage{fontspec}", "ä"), dist).build()
    assert r.ok and r.engine in ("xelatex", "lualatex")
    r = Builder(make(tmp_path / "l", "", "\\directlua{tex.print('hi')}"), dist).build()
    assert r.ok and r.engine == "lualatex"


@pytest.mark.parametrize("pre,end", [("\\usepackage[backend=biber]{biblatex}\\addbibresource{r.bib}", "\\printbibliography"), ("", "\\bibliographystyle{plain}\\bibliography{r}")])
def test_bibliography(tmp_path, dist, pre, end):
    r = Builder(make(tmp_path / "b", pre, "\\cite{k}" + end, r_bib="@article{k, author={A. Author}, title={T}, journal={J}, year={2020}}"), dist).build()
    assert r.ok and not [d for d in r.diagnostics if "undefined" in d.message.lower()], r.diagnostics


def test_index_and_glossary(tmp_path, dist):
    r = Builder(make(tmp_path / "i", "\\usepackage{makeidx}\\makeindex\\usepackage{glossaries}\\makeglossaries\\newglossaryentry{g}{name=gname,description={d}}", "a\\index{word} \\gls{g}\\printindex\\printglossaries"), dist).build()
    assert r.ok, r.errors
    b = tmp_path / "i/_build"
    assert "word" in (b / "main.ind").read_text() and "{g}" in (b / "main.gls").read_text()


def test_errors_name_file_and_line(tmp_path, dist):
    p = make(tmp_path / "e", "", "ok\n\\input{part}\nlast", part_tex="one\n\\undefinedthing\n")
    r = Builder(p, dist).build()
    assert not r.ok
    d = r.errors[0]
    assert d.file.replace("\\", "/").endswith("part.tex") and d.line == 2 and "undefinedthing" in d.message
    (p.root / "part.tex").write_text("fixed")
    assert Builder(Project(p.root), dist).build().ok  # recovers without a clean build


def test_cache(tmp_path, dist):
    p = make(tmp_path / "c", "", "text \\label{a}\\ref{a}")
    assert Builder(p, dist).build().ok
    assert Builder(Project(p.root), dist).build().cached
    (p.root / "main.tex").write_text(DOC % ("", "other"))
    r = Builder(Project(p.root), dist).build()
    assert r.ok and not r.cached


def test_missing_package_is_reported_by_name(tmp_path, dist):
    asked = []
    r = Builder(make(tmp_path / "m", "\\usepackage{no-such-package-xyz}", "x"), dist, on_missing=lambda f: asked.extend(f) or []).build()
    assert not r.ok and any("no-such-package-xyz" in f for f in asked)


@pytest.fixture(scope="module")
def ieee(tmp_path_factory, samples, dist):
    p = Project(import_any(samples / "ieee-journal", tmp_path_factory.mktemp("s") / "ieee"))
    assert Builder(p, dist).build().ok
    return p, SyncTeX.load(p.pdf.with_suffix(".synctex"), p.main.parent)


def test_synctex_there_and_back(ieee):
    p, s = ieee
    n = ok = 0
    for f in p.tex_files():
        top = p.text(f).split("\\maketitle")[0].count("\n") if f == p.main else 0  # authors and notes have no place of their own
        for i, line in enumerate(p.text(f).split("\n"), 1):
            if i <= top:
                continue
            if len(line) > 60 and not line.lstrip().startswith(("%", "\\")) and "&" not in line:
                hs = s.forward(f, i)
                n += 1
                if hs:
                    back = s.inverse(hs[0].page, hs[0].x + 20, hs[0].y + hs[0].h / 2)
                    ok += bool(back and back[0].resolve() == f.resolve() and abs(back[1] - i) <= 2)
    assert n >= 5 and ok / n >= 0.9, (ok, n)


def test_synctex_agrees_with_the_reference_program(ieee, dist):
    """The same clicks, answered by our reader and by the synctex program of TeX Live."""
    p, s = ieee
    exe = dist.tool("synctex")
    if not exe:
        pytest.skip("no synctex program")
    same = n = 0
    for page in (1, 2):
        for x in (100, 400):
            for y in range(180, 700, 65):
                r = process.run([exe, "edit", "-o", f"{page}:{x}:{y}:{p.pdf}"], cwd=p.main.parent, timeout=20)
                a, b = re.search(r"^Input:(.*)$", r.output, re.M), re.search(r"^Line:(\d+)", r.output, re.M)
                mine = s.inverse(page, x, y)
                if not (a and b and mine) or not a[1].strip().endswith(".tex"):
                    continue
                n += 1
                same += a[1].strip().replace("\\", "/").split("/")[-1] == mine[0].name and abs(int(b[1]) - mine[1]) <= 3
    assert n >= 15 and same / n >= 0.75, (same, n)


def test_cancelled_build_asks_for_no_package(tmp_path):
    from latexjournaleditor.build.engine import Builder, BuildResult
    from latexjournaleditor.core.process import CancelToken
    from latexjournaleditor.project.model import Project

    (tmp_path / "main.tex").write_text(r"\documentclass{article}\begin{document}x\end{document}")
    asked, k = [], CancelToken()
    b = Builder(Project(tmp_path), None, on_missing=lambda f: asked.append(f) or f, token=k)
    b.dist = type("D", (), {"invalidate": lambda s: None})()
    res = BuildResult(False, None, "pdflatex", "")
    assert b._install(["x.sty"], res) and asked
    k.cancel()
    assert not b._install(["y.sty"], res) and len(asked) == 1
