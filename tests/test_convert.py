"""Conversions between real journal classes: content, structure, the build, and the original."""

import shutil
import zipfile
from collections import Counter

import pytest

from latexjournaleditor.build.engine import Builder
from latexjournaleditor.convert.engine import Converter
from latexjournaleditor.convert.manuscript import read
from latexjournaleditor.core.fsutil import sha256
from latexjournaleditor.latex.parser import parse
from latexjournaleditor.project.archive import import_any
from latexjournaleditor.project.model import Project
from latexjournaleditor.templates.library import Library


def tree(d):
    return {p.relative_to(d).as_posix(): sha256(p) for p in d.rglob("*") if p.is_file()}


def run(src, target, out, dist, **k):
    t, s = Library().directory(target) if isinstance(target, str) else (target, "")
    c = Converter(src, t, dist, sample=s or None)
    c.analyse()
    return c.convert(out, **k), c


def wide(r):
    return [d for d in r.build.diagnostics if d.code == "overfull" and d.data.get("points", 0) > 30]


PAIRS = [("ieee-journal", "elsarticle-num"), ("elsevier-article", "ieee-trans"), ("ieee-journal", "elsarticle-harv"), ("elsevier-article", "ieee-conf"),
         ("ieee-journal", "llncs"), ("elsevier-article", "aps"), ("ieee-journal", "acmart"), ("elsevier-article", "arxiv")]


@pytest.mark.parametrize("src,target", PAIRS)
def test_conversion(tmp_path, dist, samples, src, target):
    before = tree(samples / src)
    r, c = run(samples / src, target, tmp_path / "out", dist)
    assert tree(samples / src) == before and r.source_intact
    assert r.build.ok, [d.message for d in r.build.errors]
    assert r.integrity.ok, [(x.name, x.missing, x.added) for x in r.integrity.checks if not x.ok]
    assert not wide(r), wide(r)
    assert r.zip.is_file() and r.report.is_file()
    text = "".join(Project(r.out, r.main).text(p) for p in Project(r.out, r.main).tex_files())
    assert ("IEEEauthorblock" not in text and "IEEEPARstart" not in text) or target.startswith("ieee")
    assert "\\cortext" not in text or target.startswith("els")
    assert not parse(r.main.read_text("utf-8")).issues
    if target in ("ieee-trans", "ieee-conf", "aps"):
        assert c.pr.columns == 2
    # the ZIP is complete: it builds from an empty folder
    if (src, target) in PAIRS[:2]:
        with zipfile.ZipFile(r.zip) as z:
            assert not [n for n in z.namelist() if n.endswith((".log", ".aux")) or ".galley/" in n]
        root = import_any(r.zip, tmp_path / "again")
        assert Builder(Project(root), dist).build().ok


@pytest.mark.parametrize("src,there,back", [("ieee-journal", "elsarticle-num", "ieee-trans"), ("elsevier-article", "ieee-trans", "elsarticle-num")])
def test_there_and_back_keeps_the_science(tmp_path, dist, samples, src, there, back):
    a, _ = run(samples / src, there, tmp_path / "a", dist, build=False)
    b, _ = run(a.out, back, tmp_path / "b", dist)
    assert b.build.ok and b.integrity.ok
    x, y = read(Project(samples / src)), read(Project(b.out, b.main))
    assert [z.plain for z in x.authors] == [z.plain for z in y.authors]
    assert [z.emails for z in x.authors] == [z.emails for z in y.authors]
    assert x.title.split() == y.title.split() and x.abstract.split() == y.abstract.split() and x.keywords == y.keywords

    def facts(root, main):
        p = Project(root, main)
        docs = [p.parsed(f)[0] for f in p.tex_files()]
        return Counter(m.arg().strip() for d in docs for m in d.macros("label")), Counter(e.name.removeprefix("IEEE") for d in docs for e in d.envs("equation", "align", "theorem", "proof", "IEEEproof", "tabular"))

    assert facts(samples / src, None) == facts(b.out, b.main)


CLS = r"""\NeedsTeXFormat{LaTeX2e}\ProvidesClass{jxyz}[2026/01/01 Journal of XYZ]
\LoadClass[10pt,twocolumn]{article}\RequirePackage{graphicx,amsmath,authblk}\RequirePackage[numbers]{natbib}
\newcommand{\manuscriptid}[1]{\gdef\@msid{#1}}\newcommand{\keywords}[1]{\par\noindent\textbf{Keywords:} #1\par}
\newenvironment{acknowledgements}{\section*{Acknowledgements}}{}
\def\@oddhead{\@msid\hfil\thepage}
"""
SAMPLE = r"""\documentclass{jxyz}
\begin{document}
\manuscriptid{XYZ-0000}
\title{Sample}
\author[1]{First Author}
\affil[1]{Some University}
\maketitle
\begin{abstract}Text.\end{abstract}
\keywords{one, two}
\section{Introduction}Text \cite{a}.
\begin{acknowledgements}Thanks.\end{acknowledgements}
\bibliographystyle{unsrtnat}
\bibliography{refs}
\end{document}
"""


@pytest.fixture
def unseen(tmp_path):
    d = tmp_path / "jxyz"
    d.mkdir()
    (d / "jxyz.cls").write_text(CLS)
    (d / "sample.tex").write_text(SAMPLE)
    return d


def test_template_nobody_has_seen(tmp_path, dist, samples, unseen):
    r, c = run(samples / "elsevier-article", unseen, tmp_path / "out", dist)
    t = r.main.read_text("utf-8")
    assert r.build.ok and r.integrity.ok and c.pr.columns == 2 and not wide(r)
    assert "\\documentclass{jxyz}" in t and "\\begin{acknowledgements}" in t and "\\keywords{" in t and "{unsrtnat}" in t
    assert "\\manuscriptid{XYZ-0000}" in t and any("manuscriptid" in x for x in r.review)  # taken over, and pointed out
    assert "Some University" not in t and "First Author" not in t


def test_unknown_macros_and_text_survive(tmp_path, samples):
    src = tmp_path / "m"
    shutil.copytree(samples / "ieee-journal", src)
    s = (src / "main.tex").read_text("utf-8")
    odd = "\\weird[opt]{Körper 12.75}{x} and 7.5\\,\\% of cases % note to self\n"
    (src / "main.tex").write_text(s.replace("\\section{Conclusion}", "\\section{Conclusion}\n\\providecommand{\\weird}[3][]{#2}" + odd, 1), "utf-8")
    r, _ = run(src, "elsarticle-num", tmp_path / "out", None, build=False)
    text = "".join(p.read_text("utf-8") for p in r.out.rglob("*.tex"))
    assert odd.strip() in text and r.integrity.ok


def test_integrity_check_notices_damage(tmp_path, samples):
    from latexjournaleditor.convert.integrity import compare

    d = tmp_path / "x"
    shutil.copytree(samples / "elsevier-article", d)
    a, m = Project(samples / "elsevier-article"), d / "manuscript.tex"
    s = m.read_text("utf-8")
    assert compare(a, Project(d)).ok
    for old, new, name in (("0.51", "0.15", "Numbers"), ("\\citep{kalman1960}", "", "Citations"), ("\\label{sec:model}", "", "Labels"), ("accurate enough", "accurate", "Words"), ("\\rho c", "\\rho d", "Equations")):
        assert old in s, old
        m.write_text(s.replace(old, new, 1), "utf-8")
        bad = [x.name for x in compare(a, Project(d)).checks if not x.ok]
        assert any(b.startswith(name) for b in bad), (name, bad)


def test_left_out_words_do_not_hide_lost_ones(tmp_path, samples):
    """The converter says that it left out "Member IEEE". A sentence that is lost at the same time must still be found."""
    from latexjournaleditor.convert.integrity import compare

    a = tmp_path / "a"
    b = tmp_path / "b"
    text = "\\documentclass{article}\\begin{document}Member IEEE\n\\section{One}A Member of the IEEE wrote this.\\section{Two}Second part here.\\end{document}"
    for d, t in ((a, text), (b, text.replace("Member of the IEEE wrote", "wrote"))):
        d.mkdir()
        (d / "main.tex").write_text(t, "utf-8")
    r = compare(Project(a), Project(b), dropped=["Member of the IEEE"])
    assert r.get("Words").result == "explained" and not r.ok
    assert r.get("Text of each section, word for word").missing == ["One: Member of the IEEE"]
    (b / "main.tex").write_text(text.replace("A Member of", "Member A of"), "utf-8")
    r = compare(Project(a), Project(b))
    assert r.get("Words").ok and not r.ok  # the same words in another order


def test_report_says_what_left_the_paper(tmp_path, samples):
    r, _ = run(samples / "ieee-journal", "elsarticle-num", tmp_path / "out", None, build=False)
    w = r.integrity.get("Words")
    assert w.ok and w.result == "explained" and w.saved and "Member" in w.left_out
    t = r.report.with_suffix(".md").read_text("utf-8")
    assert "Membership grade: Alex Sample, Member, IEEE" in t and "accounted for" in t and "nothing lost" not in t and "Manuscript received" in t


@pytest.mark.parametrize("src,want", [
    (r"Alex~Sample,~\IEEEmembership{Member,~IEEE,} Bo~Two, and~Cy~Three,~\IEEEmembership{Fellow,~IEEE}", [("Alex Sample", 0, 1), ("Bo Two", 0, 0), ("Cy Three", 0, 1)]),
    (r"A. One,$^{1,*}$ B. Two,$^2$ and C. Three$^1$", [("A. One", 2, 0), ("B. Two", 1, 0), ("C. Three", 1, 0)]),
    (r"$^1$A. One, $^{2,3}$B. Two and $^1$C. Three", [("A. One", 1, 0), ("B. Two", 2, 0), ("C. Three", 1, 0)]),
    (r"A. One$^1$\thanks{x}, B. Two\orcidlink{0000}", [("A. One", 1, 1), ("B. Two", 0, 1)]),
])
def test_marks_and_grades_stay_with_their_author(src, want):
    from latexjournaleditor.convert.manuscript import split_names
    from latexjournaleditor.latex.parser import parse

    assert [(a, len(m), len(e)) for a, m, e in split_names(parse(src).children, "")] == want


def test_grades_are_the_same_after_ieee_to_ieee(tmp_path, samples):
    r, _ = run(samples / "ieee-journal", "ieee-trans", tmp_path / "out", None, build=False)
    t = " ".join(r.main.read_text("utf-8").replace("~", " ").split())
    assert r"Alex Sample, \IEEEmembership{Member, IEEE,}" in t and "uster, and" in t and r"Exemple, \IEEEmembership{Senior Member, IEEE}" in t


@pytest.mark.parametrize("extra,kept", [("", False), (r"\captionsetup{font=small}", True)])
def test_ieee_captions_stay_ieee(tmp_path, samples, extra, kept):
    """subcaption changes "Fig. 1." into "Fig. 1:". It goes, unless the text needs its commands."""
    src = tmp_path / "m"
    shutil.copytree(samples / "elsevier-article", src)
    f = src / "manuscript.tex"
    f.write_text(f.read_text("utf-8").replace("\\begin{document}", extra + "\n\\begin{document}", 1), "utf-8")
    r, _ = run(src, "ieee-trans", tmp_path / "out", None, build=False)
    t = r.main.read_text("utf-8")
    assert ("{subcaption}" in t) == kept and ("\\subfloat[" in t) != kept
    assert any("caption package overrides" in x for x in r.review) == kept
    assert r.integrity.ok


def test_doubled_words_are_reported(tmp_path, dist):
    from latexjournaleditor.convert.engine import doubled_words
    from latexjournaleditor.core import process

    (tmp_path / "a.tex").write_text(r"\documentclass{article}\begin{document}See Appendix Appendix A and Section 2.\end{document}")
    process.run([dist.tool("pdflatex"), "a.tex"], cwd=tmp_path, env=dist.env(), timeout=60)
    w = doubled_words(tmp_path / "a.pdf")
    assert len(w) == 1 and "Appendix Appendix" in w[0]


def test_no_copy_of_the_manuscript_stays_behind(tmp_path, samples, monkeypatch):
    """The work folder holds unpublished text. It goes after a conversion, and after a crash at the next one."""
    import os
    import time

    from latexjournaleditor import cli

    monkeypatch.setenv("LJE_HOME", str(tmp_path / "home"))
    work = tmp_path / "home" / "conversions"
    old, new, other = (work / n for n in ("20200101-000000-000000-abc", "20200101-000000-000001-abc", "mine"))
    for d in (old, new, other):
        d.mkdir(parents=True)
        (d / "main.tex").write_text("secret")
    os.chmod(old / "main.tex", 0o444)
    for d in (old, other):
        os.utime(d, (time.time() - 3 * 86400,) * 2)
    assert cli.main(["convert", str(samples / "ieee-journal"), "elsarticle-num", "-o", str(tmp_path / "out"), "--no-build"]) == 0
    assert sorted(d.name for d in work.iterdir()) == [new.name, "mine"]
    assert (tmp_path / "out" / "main.tex").is_file()


def test_refuses_to_write_into_the_original(tmp_path, samples):
    src = tmp_path / "m"
    shutil.copytree(samples / "ieee-journal", src)
    t, s = Library().directory("elsarticle-num")
    c = Converter(src, t, None, sample=s)
    for out in (src, src / "sub"):
        with pytest.raises(ValueError):
            c.convert(out)
    (tmp_path / "full").mkdir()
    (tmp_path / "full/x").write_text("x")
    with pytest.raises(FileExistsError):
        c.convert(tmp_path / "full")


def test_cancel(tmp_path, samples):
    from latexjournaleditor.core.process import CancelToken

    t, s = Library().directory("elsarticle-num")
    k = CancelToken()
    k.cancel()
    with pytest.raises(InterruptedError):
        Converter(samples / "ieee-journal", t, None, sample=s, token=k).analyse()
