"""Problems that can be seen without compiling. Runs while the user types."""

from __future__ import annotations

from pathlib import Path

from ..core.diagnostics import Diagnostic, Severity
from ..project.model import IMAGE_EXTS, Project
from ..texenv import packages as pk
from .parser import Document, Env, Macro

E, W, I = Severity.ERROR, Severity.WARNING, Severity.INFO


def syntax(doc: Document, file: str = "") -> list[Diagnostic]:
    out = [Diagnostic(Severity(i.severity), i.message, file, doc.line_of(i.pos), i.code, "lint", data={"pos": i.pos}) for i in doc.issues]

    def add(sev, msg, pos, code, hint="", **data):
        out.append(Diagnostic(sev, msg, file, doc.line_of(pos), code, "lint", hint, {"pos": pos, **data}))

    for n in doc.live():
        if n.kind == "math" and n.src.startswith("$$"):
            add(W, "$$ ... $$ is plain TeX and gives wrong spacing in LaTeX", n.start, "dollars", "Use \\[ ... \\]", fix=("\\[" + n.inner + "\\]", n.start, n.end))
        elif isinstance(n, Env):
            if n.name in ("eqnarray", "eqnarray*"):
                add(W, f"{n.name} is obsolete and has wrong spacing", n.start, "eqnarray", "Use align from amsmath")
            if n.name in ("figure", "figure*", "table", "table*"):
                names = [(m.name, m.start) for m in n.children if isinstance(m, Macro) and m.name in ("caption", "label")]
                caps = [p for k, p in names if k == "caption"]
                labs = [p for k, p in names if k == "label"]
                if caps and labs and labs[0] < caps[0] and len(caps) == 1:
                    add(W, "\\label stands before \\caption, so references show the section number", labs[0], "label-order", "Move \\label after \\caption")
        elif isinstance(n, Macro):
            if n.name in ("bf", "it", "rm", "sf", "tt", "sc", "sl") and doc.text[: n.start].count("\\begin{document}"):
                add(I, f"\\{n.name} is an old font command", n.start, "oldfont", f"Use \\text{n.name}{{...}}")
    return out


def check_file(proj: Project, p: Path, find=None, bib_keys: set[str] | None = None) -> list[Diagnostic]:
    """Everything about one file, with references resolved in the whole project."""
    doc, f = proj.parsed(p)
    name = proj.rel(p)
    out = syntax(doc, name) if p.suffix.lower() not in (".sty", ".cls") else []
    if p.suffix.lower() not in (".tex", ".ltx"):
        return out
    files = proj.tex_files()
    if p not in files:
        return out
    labels: dict[str, list[tuple[Path, int]]] = {}
    for q in files:
        for k, ps in proj.parsed(q)[1].labels.items():
            labels.setdefault(k, []).extend((q, i) for i in ps)
    known = labels.keys()
    dynamic = any("#" in k or "\\" in k for k in known)

    def add(sev, msg, pos, code, hint="", **data):
        out.append(Diagnostic(sev, msg, name, doc.line_of(pos), code, "lint", hint, {"pos": pos, **data}))

    for k, pos in f.refs:
        if k not in known and not dynamic and "#" not in k and "\\" not in k:
            near = _near(k, known)
            add(W, f"No \\label{{{k}}} in the project", pos, "ref", f"Did you mean {near}?" if near else "", key=k, near=near)
    for k, ps in labels.items():
        if len(ps) > 1:
            for q, i in ps:
                if q == p:
                    add(W, f"The label {k} is defined {len(ps)} times", i, "dup-label", key=k)
    if bib_keys is not None:
        for k, pos in f.cites:
            if k not in bib_keys and "#" not in k and "\\" not in k:
                near = _near(k, bib_keys)
                add(W, f"No bibliography entry for {k}", pos, "cite", f"Did you mean {near}?" if near else "", key=k, near=near)
    for d in proj.deps():
        if d.file == p and d.path is None and d.kind in ("tex", "image", "bib"):
            if d.kind in ("bib", "image") and find and find(d.ref if Path(d.ref).suffix else d.ref + (".bib" if d.kind == "bib" else ".pdf")):
                continue
            add(E if d.kind == "tex" else W, f"File not found: {d.ref}", d.pos, "file", f"Tried {', '.join(IMAGE_EXTS)}" if d.kind == "image" else "", key=d.ref)
    if doc.macro("documentclass"):
        out += pk.check(doc, name)
        if find:
            for n, _, pos in f.packages:
                if not proj._candidate(n + ".sty", p.parent) and not find(n + ".sty"):
                    add(W, f"The package {n} is not installed", pos, "package", "Install it from the Tools tab, or build the project to be asked", package=n)
    return out


def _near(k: str, known) -> str:
    import difflib

    m = difflib.get_close_matches(k, list(known), 1, 0.75)
    return m[0] if m else ""


def bib_keys(proj: Project) -> set[str] | None:
    """Keys of all bibliography files, or None if the bibliography cannot be read."""
    from ..biblio.bibtex import parse_bib

    out: set[str] = set()
    found = False
    for b in proj.bib_files():
        out |= {e.key for e in parse_bib(proj.text(b)).entries}
        found = True
    for p in proj.tex_files():
        items = proj.parsed(p)[1].bibitems
        if items:
            out |= set(items)
            found = True
    if any(d.kind == "bib" and d.path is None for d in proj.deps()):
        return None
    return out if found or not any(proj.parsed(p)[1].bibs for p in proj.tex_files()) else None

