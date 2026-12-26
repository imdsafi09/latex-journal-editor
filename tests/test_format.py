"""Formatting commands: what they write, and what they refuse."""

import pytest

from latexjournaleditor.latex import format as F
from latexjournaleditor.latex.edits import apply
from latexjournaleditor.latex.parser import parse

T = "\\documentclass{article}\n\\begin{document}\nSee \\textsc{big} and \\cite{abc} or \\ref{x}. End\n\\end{document}\n"


def bold(find, off=0, n=0, t=T):
    i = t.index(find) + off
    c = F.style(parse(t), i, i + n, "bold")
    return c.refused or apply(t, c.edits)


def test_cursor_inside_a_command_name_goes_before_the_command():
    assert "See \\textbf{}\\textsc{big}" in bold("\\textsc", 4)


def test_selection_never_cuts_a_command_name():
    assert "\\textbf{\\textsc{big} and}" in bold("extsc", 0, len("extsc{big} and"))
    assert "\\textbf{big}" in bold("big", 0, 3)


@pytest.mark.parametrize("find,n", [("abc", 2), ("x}", 1)])
def test_keys_are_not_formatted(find, n):
    assert "name that LaTeX uses" in bold(find, 0, n)


def test_selection_over_the_end_of_the_document():
    assert "\\end{document}" not in bold("End", 0, 19)


def test_bold_twice_gives_the_same_text():
    once = bold("End", 0, 3)
    i = once.index("End")
    c = F.style(parse(once), i, i + 3, "bold")
    assert apply(once, c.edits) == T


@pytest.mark.parametrize("name", list(F.INLINE))
def test_every_style_keeps_the_rest(name):
    i = T.index("and")
    c = F.style(parse(T), i, i + 3, name)
    s = apply(T, c.edits)
    assert s[s.index("See") :].replace(s[s.index("See") :].split("\\textsc{big} ")[1].split(" \\cite")[0], "and") == T[T.index("See") :]
