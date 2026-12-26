import random
import time

import pytest

from latexjournaleditor.latex.parser import Env, Macro, Math, parse, to_plain


def check(doc):
    """Spans tile the text, and children stay inside their parent, in order."""
    assert "".join(n.src for n in doc.children) == doc.text
    for n in doc.walk():
        pos = n.start
        for c in n.children:
            assert c.start >= pos and c.end <= n.end, (n, c)
            pos = c.end


SAMPLE = r"""\documentclass[journal]{IEEEtran}
\usepackage{amsmath} % maths
\newcommand{\be}{\begin{equation}}
\newcommand{\ee}{\end{equation}}
\newcommand{\norm}[2][2]{\left\lVert #2\right\rVert_{#1}}
\def\R{\mathbb{R}}
\begin{document}
\title{A \emph{Fine} Title}
\be\label{eq:a} x^2 = \norm{y} \ee

Cost is 5\% and $a<b$, see \cite[p.~2]{knuth,lamport}. \verb|\begin{x}|
\begin{lstlisting}[language=C]
  if (a) { // unbalanced $ %
\end{lstlisting}
\begin{tabular}{l|c} a & b \\[2pt] c & d \\ \end{tabular}
\end{document}
"""


def test_structure():
    d = parse(SAMPLE)
    check(d)
    assert not d.issues
    assert [e.name for e in d.document.children if isinstance(e, Env)] == ["equation", "lstlisting", "tabular"]
    assert d.macro("cite").mand[0].inner == "knuth,lamport"
    assert d.macro("cite").opt[0].inner == "p.~2"
    assert d.macro("norm").arg() == "y"
    assert d.defs["R"].body == r"\mathbb{R}"
    assert to_plain(d.macro("title").mand[0].children) == "A Fine Title"


@pytest.mark.parametrize("src,code", [
    ("a { b", "open-brace"), ("a } b", "stray-brace"), (r"\begin{a} x", "open-env"), (r"x \end{a}", "stray-end"),
    ("$x\n\ny", "open-math"), (r"\begin{a}\begin{b}\end{a}", "open-env"), (r"\verb|x", "open-verb"), (r"\[ x", "open-math"),
])
def test_errors(src, code):
    d = parse(src)
    check(d)
    assert code in [i.code for i in d.issues]


@pytest.mark.parametrize("src", [r"\frac12", "$\\frac12+\\sqrt[3]{x}$", r"\section*{A}\label{b}", r"a\\[2pt] [b]", r"\\ [text]", "%", "\\",
    "\\begin", r"\begin{", r"\newcommand", "$$x$$", r"\(a\)", r"\newcommand\foo[1]{\begin{x}#1}", "\\cite\n\n{a}"])
def test_lossless_small(src):
    check(parse(src))


def test_lossless_fuzz():
    rnd = random.Random(7)
    parts = ["{", "}", "[", "]", "$", "$$", "\\", "\\\\", "%", "\n", "\n\n", " ", "a", r"\begin{equation}", r"\end{equation}", r"\begin{x}",
             r"\end{x}", r"\cite", r"\frac", r"\[", r"\]", r"\(", r"\)", r"\verb|", r"\newcommand", r"\def\a", r"\be", r"\ee", "#1", "&",
             r"\newcommand{\be}{\begin{equation}}", r"\newcommand{\ee}{\end{equation}}", r"\begin{verbatim}", r"\end{verbatim}", "é", "*"]
    for _ in range(6000):
        check(parse("".join(rnd.choice(parts) for _ in range(rnd.randint(1, 30)))))


def test_deep_nesting_does_not_crash():
    check(parse("{" * 5000 + "}" * 5000))
    check(parse(r"\begin{a}" * 3000))
    check(parse(r"\textbf{" * 3000))


def test_plain_accents():
    assert to_plain(r"Erd\H{o}s, M\"uller, Fran\c{c}ois, \'Alvarez, {\O}rsted -- x") == "Erdős, Müller, François, Álvarez, Ørsted – x"


def test_speed():
    big = SAMPLE.split(r"\begin{document}")[1].split(r"\end{document}")[0] * 2000
    t = time.perf_counter()
    d = parse(SAMPLE.replace(r"\title", big + r"\title"))
    dt = time.perf_counter() - t
    check(d)
    assert dt < 6, f"{len(big) >> 10} KB took {dt:.1f}s"
    print(f"{len(big) >> 10} KB in {dt:.2f}s")


def test_node_at():
    d = parse(SAMPLE)
    n = d.node_at(SAMPLE.index("a<b"))
    assert any(isinstance(a, Math) for a in [n, *n.ancestors()])
    assert isinstance(d.macro("cite"), Macro)
