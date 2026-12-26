"""Completion: what can be typed at the cursor."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..project.model import IMAGE_EXTS, Project
from . import specs, symbols


@dataclass(frozen=True)
class Item:
    label: str
    insert: str  # "|" marks the cursor
    kind: str  # command, environment, label, citation, file, package, class, symbol
    detail: str = ""


_SNIP = {
    "figure": "\\begin{figure}[tb]\n  \\centering\n  \\includegraphics[width=\\linewidth]{|}\n  \\caption{}\n  \\label{fig:}\n\\end{figure}",
    "table": "\\begin{table}[tb]\n  \\centering\n  \\caption{|}\n  \\label{tab:}\n  \\begin{tabular}{lcc}\n    \\toprule\n     &  & \\\\\n    \\midrule\n     &  & \\\\\n    \\bottomrule\n  \\end{tabular}\n\\end{table}",
    "equation": "\\begin{equation}\n  |\n  \\label{eq:}\n\\end{equation}",
    "itemize": "\\begin{itemize}\n  \\item |\n\\end{itemize}", "enumerate": "\\begin{enumerate}\n  \\item |\n\\end{enumerate}",
}
_PLAIN = """maketitle tableofcontents newpage clearpage pagebreak noindent centering small footnotesize scriptsize large Large normalsize bfseries itshape hline toprule midrule bottomrule
    cmidrule hfill vfill linewidth textwidth columnwidth displaystyle left right limits nonumber notag item appendix today LaTeX printbibliography listoffigures listoftables par smallskip medskip
    bigskip raggedright raggedleft State For If EndIf EndFor While EndWhile Require Ensure Return qquad quad""".split()
PACKAGES = """amsmath amssymb amsthm mathtools bm graphicx xcolor booktabs multirow array tabularx longtable threeparttable hyperref cleveref url natbib biblatex cite siunitx algorithm algpseudocode
    algorithm2e algorithmic listings subcaption caption float geometry fancyhdr setspace enumitem microtype babel inputenc fontenc lmodern newtxtext newtxmath tikz pgfplots glossaries nomencl orcidlink
    soul ulem lineno todonotes makecell adjustbox rotating stfloats balance lipsum csquotes textcomp upgreek physics mathrsfs dsfont chemformula mhchem changes""".split()
CLASSES = "article report book IEEEtran elsarticle cas-sc cas-dc llncs acmart revtex4-2 sn-jnl mdpi interact oup-authoring-template standalone beamer".split()


@lru_cache(maxsize=1)
def commands() -> tuple[Item, ...]:
    out: dict[str, Item] = {}
    for n, sp in specs.MACROS.items():
        out[n] = Item("\\" + n, "\\" + n + _args(sp), "command", specs_text(sp))
    for n in _PLAIN:
        out.setdefault(n, Item("\\" + n, "\\" + n, "command"))
    for c, ch in symbols.CHAR.items():
        if c[1:].isalpha():
            out.setdefault(c[1:], Item(c, c, "symbol", ch + (f"  ({symbols.PACKAGE[c]})" if c in symbols.PACKAGE else "")))
    for c in symbols.FUNCTIONS:
        out.setdefault(c[1:], Item(c, c, "command", "function"))
    return tuple(sorted(out.values(), key=lambda i: i.label.lower()))


def _args(sp: str) -> str:
    n = sum(ch in "mud" for ch in sp)
    return "{|}" + "{}" * (n - 1) if n else ""


def specs_text(sp: str) -> str:
    return "".join({"o": "[ ]", "s": "*", "D": ""}.get(c, "{ }") for c in sp)


_CMD = re.compile(r"\\([A-Za-z@]*)$")
_ARG = re.compile(r"\\([A-Za-z]+)\*?((?:\s*\[[^\[\]]*\]|\s*\{[^{}]*\})*)\s*\{([^{}]*)$")


def context(before: str) -> tuple[str, str]:
    """(what, typed so far) for the text before the cursor on its line."""
    if m := _CMD.search(before):
        return "command", m[0]
    if m := _ARG.search(before):
        name, typed = m[1], m[3]
        last = typed.rsplit(",", 1)[-1].lstrip()
        if name in ("begin", "end"):
            return name, typed
        if name in specs.REF:
            return "label", last
        if name in specs.CITE:
            return "cite", last
        if name in ("includegraphics", "includesvg"):
            return "image", typed
        if name in ("input", "include", "subfile"):
            return "tex", typed
        if name in ("bibliography", "addbibresource"):
            return "bib", last
        if name in ("usepackage", "RequirePackage"):
            return "package", last
        if name == "documentclass":
            return "class", typed
        if name == "bibliographystyle":
            return "bst", typed
    return "", ""


def complete(proj: Project | None, file: Path | None, before: str, open_envs: list[str] = (), find=None) -> tuple[list[Item], int]:
    """Suggestions and how many characters before the cursor they replace."""
    what, typed = context(before)
    if not what:
        return [], 0
    out: list[Item] = []
    main = proj.main if proj else None
    if what == "command":
        if len(typed) < 2:
            return [], 0
        if proj:
            for p in proj.tex_files():
                d = proj.parsed(p)[0]
                out += [Item("\\" + n.lstrip("\\"), "\\" + n.lstrip("\\") + ("{|}" + "{}" * (m.nargs - 1) if m.nargs else ""), "own command", " ".join(m.body.split())[:50]) for n, m in d.defs.items() if n.lstrip("\\").isalpha()]
        have = {i.label for i in out}
        out += [i for i in commands() if i.label not in have]
    elif what == "begin":
        names = [*specs.ENVS, *specs.MATH_ENVS, "abstract", "center", "quote", *specs.INNER_MATH]
        if proj:
            for p in proj.tex_files():
                d = proj.parsed(p)[0]
                names += [*d.env_defs, *d.theorems]
        for n in sorted(set(names), key=str.lower):
            body = _SNIP[n][len(f"\\begin{{{n}") :] if n in _SNIP else f"}}\n  |\n\\end{{{n}}}"
            out.append(Item(n, n + body, "environment"))
    elif what == "end":
        out = [Item(e, e + "}", "environment", "open here") for e in reversed(open_envs)]
    elif what == "label" and proj:
        for p in proj.tex_files():
            d, f = proj.parsed(p)
            for k, ps in f.labels.items():
                out.append(Item(k, k, "label", f"{proj.rel(p)}:{d.line_of(ps[0])}"))
    elif what == "cite" and proj:
        from ..biblio.bibtex import parse_bib
        from ..biblio.refs import label

        for b in proj.bib_files():
            out += [Item(e.key, e.key, "citation", label(e)) for e in parse_bib(proj.text(b)).entries]
        for p in proj.tex_files():
            out += [Item(k, k, "citation", "") for k in proj.parsed(p)[1].bibitems]
    elif what in ("image", "tex", "bib") and proj and main:
        ext = {"image": IMAGE_EXTS, "tex": (".tex",), "bib": (".bib",)}[what]
        gd = [g for g in proj.graphics_dirs() if g.strip("./")] if what == "image" else []
        for p in proj.files():
            if p.suffix.lower() in ext and p != main and p != file:
                try:
                    n = p.relative_to(main.parent).as_posix()
                except ValueError:
                    continue
                for g in gd:
                    n = n.removeprefix(g.removeprefix("./"))
                out.append(Item(n, n if what != "tex" else n.removesuffix(".tex"), "file") if what != "bib" else Item(n, n.removesuffix(".bib"), "file"))
    elif what == "package":
        out = [Item(p, p, "package") for p in PACKAGES]
        if proj:
            out += [Item(p.stem, p.stem, "package", "in the project") for p in proj.files() if p.suffix.lower() == ".sty"]
    elif what == "class":
        out = [Item(c, c, "class") for c in CLASSES] + ([Item(p.stem, p.stem, "class", "in the project") for p in proj.files() if p.suffix.lower() == ".cls"] if proj else [])
    elif what == "bst":
        out = [Item(c, c, "style") for c in ("IEEEtran", "elsarticle-num", "elsarticle-harv", "elsarticle-num-names", "plain", "plainnat", "unsrt", "unsrtnat", "abbrv", "abbrvnat", "splncs04", "ACM-Reference-Format", "apsrev4-2", "cas-model2-names")]
    q = typed.lower()
    starts = [i for i in out if i.label.lower().startswith(q)]
    rest = [i for i in out if q and i not in starts and (q.lstrip("\\") in i.label.lower() or i.kind == "citation" and q in i.detail.lower())] if len(q) > 1 else []
    exact = [i for i in starts if i.label == typed]
    return (exact + [i for i in starts if i.label != typed] + rest)[:200], len(typed)
