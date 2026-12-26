"""Tables, formulas, MathML, bibliography files, checks and completion."""

import pytest

from latexjournaleditor.biblio.bibtex import biblatex_to_bibtex, parse_bib
from latexjournaleditor.latex.complete import complete, context
from latexjournaleditor.latex.lint import bib_keys, check_file, syntax
from latexjournaleditor.latex.mathml import paste
from latexjournaleditor.latex.mathtree import normal, parse_equation, parse_math
from latexjournaleditor.latex.parser import parse
from latexjournaleditor.project.model import Project
from latexjournaleditor.tables import model as T

TAB = r"""\begin{table}[tb]
  \centering
  \caption{A caption}
  \label{tab:a}
  \begin{tabular}{l|cc}
    \toprule
    Name & \multicolumn{2}{c}{Both} \\
    \cmidrule{2-3}
    x \& y & 1.0 & $a & b$ \\
    \multirow{2}{*}{z} & 3 & 4 \\
     & 5 & 6 \\
    \bottomrule
  \end{tabular}
\end{table}"""


def texts(t):
    return [[c.text for c in r] for r in t.cells]


def test_table_roundtrip():
    t = T.from_latex(TAB.replace("$a & b$", "$a$"))
    u = T.from_latex(t.tex())
    assert texts(t) == texts(u) and t.rules == u.rules and t.cols == u.cols and t.seps == u.seps
    assert t.cells[0][1].colspan == 2 and t.cells[2][0].rowspan == 2 and t.caption == "A caption" and t.label == "tab:a"


def test_table_rows_and_columns():
    t = T.from_latex(TAB.replace("$a & b$", "$a$"))
    before = texts(t)
    t.insert_row(1)
    t.insert_col(1)
    t.delete_col(1)
    t.delete_row(1)
    assert texts(t) == before
    t.split(0, 1)
    t.merge(0, 1, 0, 2)
    assert t.cells[0][1].colspan == 2


def test_table_text_csv_and_escapes(tmp_path):
    t = T.from_text("a\tb & c\n50%\tx_1")
    assert texts(t) == [["a", r"b \& c"], [r"50\%", r"x\_1"]]
    (tmp_path / "x.csv").write_text(T.to_csv(t), "utf-8")
    assert texts(T.from_csv(tmp_path / "x.csv")) == texts(t)


def test_no_tabularx_advice_where_the_class_breaks_it():
    t = T.from_rows([["a long description that needs very much space here"] * 4] * 3)
    assert "tabularx" in [a.action for a in T.advise(t, 246, 510)]
    assert "tabularx" not in [a.action for a in T.advise(t, 246, 510, cls="revtex4-2")]


FORMULAS = [
    r"\frac{a+b}{c}", r"x_i^2", r"\sqrt[3]{x}", r"\left( \frac{1}{2} \right)", r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", r"\sum_{i=1}^{n} i", r"\mathbf{x} \cdot \hat{y}",
    r"\unknown{a}{b} + 1", r"\text{if } x > 0", r"\int_0^\infty e^{-x}\,dx", r"a\label{q}", r"\begin{cases} 1 & x \\ 0 & y \end{cases}", r"{a \over b}", r"f'(x)", r"\left\lVert x \right\rVert_2",
]


@pytest.mark.parametrize("s", FORMULAS)
def test_formula_roundtrip(s):
    once = parse_math(s).tex()

    def flat(x):  # braces around single symbols are optional
        return normal(x.replace("{", " ").replace("}", " "))

    assert flat(once) == flat(s)
    assert parse_math(once).tex() == once


def test_equation_keeps_labels_and_lines():
    s = "\\begin{align}\n  a &= b \\label{x} \\\\\n  c &= d \\nonumber\n\\end{align}"
    e = parse_equation(s)
    assert e.env == "align" and e.labels[0] == "x" and "\\nonumber" in e.tags[1]
    assert parse_equation(e.tex()).tex() == e.tex()


def test_mathml_from_word():
    m = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>a</mi><msup><mi>b</mi><mn>2</mn></msup></mfrac><mo>≤</mo><msqrt><mi>α</mi></msqrt></math>'
    assert normal(paste(m)) in (normal(r"\frac{a}{b^{2}}\leq\sqrt{\alpha}"), normal(r"\frac{a}{b^2}\leq\sqrt{\alpha}"), normal(r"\frac{a}{b^{2}}\le\sqrt{\alpha}"))


BIB = """@string{jj = "J. Tests"}
@article{a, author={{\\"O}. Test and B, C}, title={A {DNA} study}, journal=jj, year=2020, doi={https://doi.org/10.1000/xyz}}
@book(b, title="Quoted {"}x{"}", year = 1999)
@comment{ignored}
@article{a, title={again}}
"""


def test_bib_parser():
    b = parse_bib(BIB)
    assert [e.key for e in b.entries] == ["a", "b", "a"]
    assert b.entry("a").get("journal") == "J. Tests" and b.entry("a").doi == "10.1000/xyz" and b.entry("b").year == "1999"


def test_biblatex_fields_become_bibtex():
    s, n = biblatex_to_bibtex("@article{a,\n  journaltitle = {X},\n  date = {2020-03-01},\n}\n")
    e = parse_bib(s).entries[0]
    assert n and e.get("journal") == "X" and e.year == "2020"


def test_checks(tmp_path):
    (tmp_path / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\section{A}\label{sec:a}
$$x$$ see \ref{sec:b} and \cite{nobody}
\includegraphics{missing}
\begin{figure}\label{f}\caption{c}\end{figure}
\bibliography{r}
\end{document}""", "utf-8")
    (tmp_path / "r.bib").write_text("@misc{known, title={t}}")
    p = Project(tmp_path)
    ds = check_file(p, p.main, None, bib_keys(p))
    codes = {d.code for d in ds}
    assert {"dollars", "label-order"} <= codes
    text = " ".join(d.message for d in ds)
    assert "sec:b" in text and "nobody" in text and "missing" in text
    assert not [d for d in syntax(parse("\\documentclass{article}\n\\begin{document}\nfine $x$\n\\end{document}"))]


@pytest.mark.parametrize("s,want", [("\\se", ("command", "\\se")), ("\\cite{a, b", ("cite", "b")), ("\\ref{fi", ("label", "fi")), ("\\begin{fi", ("begin", "fi")), ("plain", ("", "")), ("\\usepackage[x]{gra", ("package", "gra"))])
def test_completion_context(s, want):
    assert context(s) == want


def test_completion_offers_keys_and_own_commands(samples):
    p = Project(samples / "ieee-journal")
    assert "kalman1960" in [i.label for i in complete(p, p.main, "\\cite{kal")[0]]
    assert any(i.label == "\\vect" for i in complete(p, p.main, "\\ve")[0])
    assert any("eq:rule" in i.label for i in complete(p, p.main, "\\ref{eq")[0])
