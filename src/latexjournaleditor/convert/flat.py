"""Joins the files that hold front or back matter; leaves pure body files alone."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..latex.edits import Edit, apply
from ..latex.parser import Document, parse, parse_body
from ..project.model import Project

# A file with one of these cannot simply be carried over: parts of it move.
STRUCTURAL = {
    "title", "author", "Author", "Title", "affiliation", "affil", "address", "institute", "maketitle", "abstract", "keywords", "keyword", "usepackage",
    "documentclass", "bibliography", "bibliographystyle", "printbibliography", "addbibresource", "appendix", "appendices", "bmhead", "ead",
    "markboth", "RequirePackage", "backmatter", "IEEEtitleabstractindextext", "ifCLASSOPTIONcompsoc", "ifCLASSINFOpdf", "begin{document}",
}
STRUCTURAL_ENVS = {"abstract", "keyword", "keywords", "IEEEkeywords", "frontmatter", "thebibliography", "document", "highlights", "graphicalabstract",
                   "IEEEbiography", "IEEEbiographynophoto", "appendices", "acks", "acknowledgements", "acknowledgments", "CCSXML"}


@dataclass
class Flat:
    text: str
    doc: Document
    kept: dict[Path, str] = field(default_factory=dict)  # file -> the name it is input by
    inlined: list[Path] = field(default_factory=list)

    def everything(self) -> str:
        return self.text


def is_structural(doc: Document) -> bool:
    from .manuscript import back_kind

    for n in doc.live():
        if n.kind == "macro" and n.name in STRUCTURAL and (n.name != "author" or n.parent is None):
            return True
        if n.kind == "env" and n.name in STRUCTURAL_ENVS:
            return True
        if n.kind == "macro" and n.name in ("section", "subsection", "section*") and n.mand and back_kind(n.arg()):
            return True
    return False


def flatten(proj: Project) -> Flat:
    kept: dict[Path, str] = {}
    inlined: list[Path] = []

    def expand(p: Path, depth: int) -> str:
        doc, _ = proj.parsed(p)
        edits = []
        for m in doc.macros("input", "include", "subfile"):
            if not m.mand or depth > 12:
                continue
            name = m.arg().strip().strip('"')
            q = proj.resolve_tex(name, p.parent)
            if not q:
                continue
            sub = proj.parsed(q)[0]
            nested = [proj.parsed(proj.resolve_tex(n, q.parent))[0] for n, _ in proj.parsed(q)[1].inputs if proj.resolve_tex(n, q.parent)]
            if is_structural(sub) or any(is_structural(d) for d in nested):
                inlined.append(q)
                body = expand(q, depth + 1)
                if (cut := body.find("\\endinput")) >= 0:
                    body = body[:cut]
                edits.append(Edit(m.start, m.end, body.rstrip("\n") + "\n"))
            else:
                kept[q] = name
        return apply(doc.text, edits)

    text = expand(proj.main, 0)
    return Flat(text, parse(text), kept, inlined)


def parse_like(text: str, doc: Document) -> Document:
    return parse_body(text, doc)
