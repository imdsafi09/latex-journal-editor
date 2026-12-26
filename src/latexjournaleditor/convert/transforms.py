"""Changes to the body that a new class makes necessary.

Each rule returns edits and says in words what it did. Rules only touch commands,
never the author's sentences, numbers or formulas.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from ..latex import specs
from ..latex.edits import Edit, apply
from ..latex.parser import Document, Env, Macro, Text, parse_body


@dataclass
class Context:
    source_cls: str
    target_cls: str
    source_columns: int
    target_columns: int
    target_dialect: str
    target_natbib: bool
    target_mode: str  # numeric | authoryear
    target_biblatex: bool
    source_natbib: bool
    source_biblatex: bool
    target_commands: set[str]
    target_envs: set[str]
    off: set[str] = field(default_factory=set)  # rules the user switched off
    subfloats: bool = False  # subfigure becomes \\subfloat, so that the class keeps its caption style
    use_natbib: bool = False  # natbib is loaded in the result
    counts: Counter = field(default_factory=Counter)
    needs: set[str] = field(default_factory=set)  # packages the rules rely on
    review: list[str] = field(default_factory=list)

    def on(self, rule: str) -> bool:
        return rule not in self.off

    def did(self, what: str) -> None:
        self.counts[what] += 1


BIBLATEX_TO_NATBIB = {"parencite": "citep", "Parencite": "Citep", "textcite": "citet", "Textcite": "Citet", "autocite": "citep", "Autocite": "Citep", "supercite": "citep",
                      "footcite": "citep", "smartcite": "citep"}
NATBIB_TO_BIBLATEX = {"citep": "parencite", "citet": "textcite", "Citep": "Parencite", "Citet": "Textcite", "citealp": "cite", "citealt": "cite"}
TEXTUAL = {"citet", "Citet", "citeauthor", "citeyear", "citeyearpar", "citealt", "citealp", "Citealt", "Citealp"}
SOURCE_ONLY = {
    "linenumbers": "line numbers", "balance": "column balancing", "IEEEtriggeratref": "manual column break", "IEEEtriggercmd": "manual column break",
    "IEEEpeerreviewmaketitle": "review title page", "IEEEpubidadjcol": "publisher note spacing", "flushend": "column balancing", "IEEEdisplaynontitleabstractindextext": "title block",
    "FloatBarrier@": "", "printcredits": "generated credits", "backmatter": "section switch", "mainmatter": "section switch",
}
SOURCE_ONLY.pop("FloatBarrier@")
CONFLICTS = specs.CONFLICTS
ENV_MAP = {"IEEEproof": "proof"}


def run(text: str, like: Document, cx: Context, kind: str = "body") -> str:
    doc = parse_body(text, like)
    edits: list[Edit] = []
    for rule in (_parstart, _citations, _paths, _drop_commands, _headings, _environments, _floats, _tables, _subfloats, _tabularx):
        edits += rule(doc, cx)
    return apply(text, _dedupe(edits))


def _dedupe(es: list[Edit]) -> list[Edit]:
    out: list[Edit] = []
    for e in sorted(es, key=lambda e: (e.start, -(e.end - e.start))):
        if out and e.start < out[-1].end:
            continue  # inside a span that is already replaced
        out.append(e)
    return out


def _name_edit(m: Macro, new: str) -> Edit:
    return Edit(m.start + 1, m.start + 1 + len(m.name), new)


def env_rename(e: Env, new: str) -> list[Edit]:
    t = e.doc.text
    a = t.find("{" + e.name + "}", e.start)
    out = [Edit(a + 1, a + 1 + len(e.name), new)] if 0 <= a < e.body_start + 1 else []
    if e.closed and (b := t.find("{" + e.name + "}", e.body_end)) >= 0 and b < e.end:
        out.append(Edit(b + 1, b + 1 + len(e.name), new))
    return out


def _parstart(doc: Document, cx: Context) -> list[Edit]:
    if cx.target_dialect == "ieee-journal":
        return []
    out = []
    for m in doc.macros("IEEEPARstart", "lettrine"):
        if len(m.mand) >= 2:
            out.append(Edit(m.start, m.end, m.arg(0) + m.arg(1)))
            cx.did("Large first letter (\\IEEEPARstart) written as plain text")
        elif m.name == "lettrine" and (gs := _groups(m)):
            out.append(Edit(m.start, gs[-1].end, "".join(g.inner for g in gs[:2])))
    return out


def _groups(m: Macro) -> list:
    if not m.parent:
        ns = m.doc.children
    else:
        ns = m.parent.children
    i, out = ns.index(m) + 1, []
    while i < len(ns) and ns[i].kind == "group":
        out.append(ns[i])
        i += 1
    return out


def _citations(doc: Document, cx: Context) -> list[Edit]:
    out = []
    for m in doc.macros(*specs.CITE):
        n = m.name
        if n == "nocite":
            continue
        new = n
        if cx.source_biblatex and not cx.target_biblatex:
            new = BIBLATEX_TO_NATBIB.get(n, n)
        elif cx.target_biblatex and not cx.source_biblatex:
            new = NATBIB_TO_BIBLATEX.get(n, n)
        if not cx.target_biblatex:
            if not cx.use_natbib and new in ("citep", "Citep"):
                new = "cite"
            elif cx.use_natbib and new == "cite" and cx.target_mode == "authoryear" and not cx.source_natbib:
                # \cite prints "Author (year)" with natbib; numbered papers use it in brackets
                new = "citep"
            elif cx.use_natbib and n == "cite" and cx.source_natbib and cx.target_mode == "numeric":
                new = "cite"
        if new != n:
            out.append(_name_edit(m, new))
            cx.did(f"\\{n} changed to \\{new}")
    return out


def _paths(doc: Document, cx: Context) -> list[Edit]:
    """Files outside the main folder are copied into the project, so drop leading ../"""
    out = []
    for m in doc.macros("includegraphics", "input", "include", "bibliography", "graphicspath", "lstinputlisting"):
        if m.mand and "../" in m.arg():
            a = m.mand[-1]
            out.append(Edit(a.inner_start, a.inner_end, re.sub(r"(?:\.\./)+", "", a.inner)))
            cx.did("Path to a file outside the project folder adjusted")
    return out


def _drop_commands(doc: Document, cx: Context) -> list[Edit]:
    out = []
    for m in doc.macros(*SOURCE_ONLY):
        if m.name in cx.target_commands and m.name != "linenumbers":
            continue
        end = m.end
        t = doc.text
        if m.name in ("IEEEtriggeratref", "IEEEtriggercmd") and (g := _groups(m)):
            end = g[0].end
        out.append(Edit(m.start, end + (1 if t[end : end + 1] == "\n" else 0), ""))
        cx.did(f"\\{m.name} removed ({SOURCE_ONLY[m.name]})")
    return out


def _headings(doc: Document, cx: Context) -> list[Edit]:
    out = []
    if cx.target_dialect != "sn" and "bmhead" not in cx.target_commands:
        for m in doc.macros("bmhead"):
            out.append(_name_edit(m, "section*"))
            cx.did("\\bmhead changed to \\section*")
    return out


def _environments(doc: Document, cx: Context) -> list[Edit]:
    out = []
    for e in doc.envs():
        n = e.name
        if n in ENV_MAP and n not in cx.target_envs and not cx.target_dialect.startswith("ieee"):
            out += env_rename(e, ENV_MAP[n])
            cx.needs.add("amsthm")
            cx.did(f"Environment {n} changed to {ENV_MAP[n]}")
        elif n.startswith("IEEEeqnarray") and not cx.target_dialect.startswith("ieee"):
            cx.needs.add("IEEEtrantools")
        elif n == "strip" and cx.target_columns == 1:
            a = doc.text.index("}", e.start) + 1
            out += [Edit(e.start, a, ""), Edit(e.body_end, e.end, "")]
            cx.did("strip environment removed (single column needs no full-width strip)")
        elif n in ("eqnarray", "eqnarray*"):
            cx.review.append(f"{n} is obsolete. The equation was kept as it is; align gives better spacing.")
    for m in doc.macros("IEEEQED", "IEEEQEDhere", "IEEEQEDclosed", "IEEEQEDopen"):
        if not cx.target_dialect.startswith("ieee"):
            out.append(_name_edit(m, "qedhere" if m.name == "IEEEQEDhere" else "qed"))
            cx.needs.add("amsthm")
            cx.did(f"\\{m.name} changed to the amsthm command")
    for m in doc.macros("botrule"):
        if "botrule" not in cx.target_commands:
            out.append(_name_edit(m, "bottomrule"))
            cx.needs.add("booktabs")
            cx.did("\\botrule changed to \\bottomrule")
    return out


def _width(s: str) -> float | None:
    """Fraction of the text width in an \\includegraphics option or argument."""
    m = re.search(r"(\d*\.?\d*)\s*\\(textwidth|linewidth|columnwidth|hsize)", s)
    return (float(m[1]) if m[1] not in ("", ".") else 1.0) if m else None


def _floats(doc: Document, cx: Context) -> list[Edit]:
    out: list[Edit] = []
    if not cx.on("floats"):
        return out
    for e in doc.envs("figure", "figure*", "table", "table*", "algorithm", "algorithm*"):
        star = e.name.endswith("*")
        base = e.name.rstrip("*")
        opt = e.opt[0] if e.opt else None
        # CAS uses keys: \begin{table}[width=.9\linewidth,cols=4,pos=h]
        if opt and "=" in opt.inner and cx.target_dialect != "cas":
            m = re.search(r"pos\s*=\s*([!htbpH]+)", opt.inner)
            out.append(Edit(opt.start, opt.end, f"[{m[1]}]" if m else ""))
            cx.did("CAS float options changed to a standard position")
        if cx.source_columns == 2 and cx.target_columns == 1 and star:
            out += env_rename(e, base)
            cx.did(f"{e.name} changed to {base} (single column)")
        elif cx.source_columns == 1 and cx.target_columns == 2 and not star and base != "algorithm" and _wide(e, base):
            out += env_rename(e, base + "*")
            if opt and re.fullmatch(r"[!hH]+", opt.inner.strip()):
                out.append(Edit(opt.inner_start, opt.inner_end, "t"))
            cx.did(f"{base} changed to {base}* (too wide for one column)")
        elif cx.source_columns == 1 and cx.target_columns == 2 and not star:
            # The float is as wide as one column now; \textwidth would be two.
            for m in e.walk():
                if isinstance(m, Macro) and m.name == "textwidth":
                    out.append(_name_edit(m, "columnwidth"))
                    cx.did("Width relative to \\textwidth changed to \\columnwidth inside a one-column float")
            for m in e.walk():
                if isinstance(m, Macro) and m.name == "includegraphics" and m.opt and "\\textwidth" in m.opt[0].inner and not any(isinstance(x, Macro) and x.name == "textwidth" for x in m.walk()):
                    o = m.opt[0]
                    out.append(Edit(o.inner_start, o.inner_end, o.inner.replace("\\textwidth", "\\columnwidth")))
    return out


def _wide(e: Env, base: str) -> bool:
    """Whether a single-column float needs the full width of a two-column page."""
    if base == "figure":
        subs = [x for x in e.walk() if isinstance(x, Env) and x.name in ("subfigure", "minipage")] + [x for x in e.walk() if isinstance(x, Macro) and x.name in ("subfloat", "subfigure")]
        pics = [x for x in e.walk() if isinstance(x, Macro) and x.name == "includegraphics"]
        return len(subs) > 1 or len(pics) > 1
    for t in e.walk():
        if isinstance(t, Env) and t.name in ("tabular", "tabularx", "tabular*", "tabulary"):
            if table_columns(t) >= 7:
                return True
            if t.name != "tabular" and "\\textwidth" in "".join(a.src for a in t.args):
                return any(len(max(re.split(r"&|\\\\", t.body), key=len)) > 28 for _ in [0])
    return False


def table_columns(t: Env) -> int:
    spec = t.mand[-1].inner if t.mand else ""
    spec = re.sub(r"@\s*\{(?:[^{}]|\{[^{}]*\})*\}|[!<>]\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", spec)
    spec = re.sub(r"\*\s*\{(\d+)\}\s*\{([^{}]*)\}", lambda m: m[2] * min(int(m[1]), 99), spec)
    spec = re.sub(r"\{(?:[^{}]|\{[^{}]*\})*\}|\[[^\]]*\]", "", spec)
    return len(re.findall(r"[a-zA-Z]", spec))


def _tables(doc: Document, cx: Context) -> list[Edit]:
    out = []
    if "tblwidth" not in cx.target_commands:
        for m in doc.macros("tblwidth"):
            out.append(_name_edit(m, "linewidth"))
            cx.did("\\tblwidth changed to \\linewidth")
    if cx.target_dialect != "cas" and "tbl" not in cx.target_commands:
        for m in doc.macros("tbl"):
            out.append(_name_edit(m, "caption"))
            cx.did("\\tbl changed to \\caption")
    return out


_CAPTION_COMMANDS = ("captionsetup", "captionof", "subcaption", "subcaptionbox", "ContinuedFloat", "DeclareCaptionFormat", "DeclareCaptionLabelFormat", "DeclareCaptionStyle", "DeclareCaptionFont", "captionlistentry")


def needs_caption_package(doc: Document) -> bool:
    """Whether the text uses commands that only the caption or subcaption package has."""
    return bool(doc.macro(*_CAPTION_COMMANDS)) or any(doc.text.startswith("\\caption*", m.start) for m in doc.macros("caption"))


def _subfloats(doc: Document, cx: Context) -> list[Edit]:
    """subfigure environments become \\subfloat where the class breaks the subcaption package."""
    if not cx.subfloats:
        return []
    out = []
    for e in doc.envs("subfigure", "subtable"):
        cap = next((m for m in e.walk() if isinstance(m, Macro) and m.name == "caption" and m.mand), None)
        lab = next((m for m in e.walk() if isinstance(m, Macro) and m.name == "label"), None)
        width = e.mand[0].inner if e.mand else "0.48\\linewidth"
        body = e.body
        for m in sorted((x for x in (cap, lab) if x), key=lambda x: -x.start):
            body = body[: m.start - e.body_start] + body[m.end - e.body_start :]
        body = "\n".join(s for s in body.split("\n") if s.strip()).strip()
        out.append(Edit(e.start, e.end, f"\\subfloat[{{{cap.arg() if cap else ''}}}{lab.src if lab else ''}]{{\\begin{{minipage}}[b]{{{width}}}\\centering\n    {body}\n  \\end{{minipage}}}}"))
        fl = next((a for a in e.ancestors() if isinstance(a, Env) and a.name in ("figure", "table")), None)
        if fl and cx.source_columns == 1 and cx.target_columns == 2 and not _wide(fl, fl.name):
            out[-1] = Edit(e.start, e.end, re.sub(r"\\textwidth(?![A-Za-z])", r"\\columnwidth", out[-1].text))
        cx.needs.add("subfig")
        cx.did(f"{e.name} changed to \\subfloat (subcaption " + ("does not work with the class)" if "subcaption" in CONFLICTS.get(cx.target_cls, ()) else "overrides the captions of the journal)"))
    return out


def _tabularx(doc: Document, cx: Context) -> list[Edit]:
    """X columns get a fixed width where the class breaks the tabularx package."""
    if "tabularx" not in CONFLICTS.get(cx.target_cls, ()):
        return []
    from ..tables import model as T

    out = []
    for e in doc.envs("tabularx"):
        if len(e.mand) < 2:
            continue
        spec = e.mand[1]
        n = len(re.findall(r"X", re.sub(r"\{[^{}]*\}", "", spec.inner)))
        fl = next((a for a in e.ancestors() if isinstance(a, Env) and a.name in ("table", "table*")), None)
        full = 510.0 if cx.target_columns == 1 or fl and fl.name.endswith("*") else 246.0
        try:
            t = T.from_latex(e.src)
            keep = [i for i, c in enumerate(t.cols) if "X" not in c]
            other = sum(T.estimate_width(T.Table([[r[i]] for r in t.cells], [t.cols[i]])) for i in keep) / full
        except (ValueError, IndexError, T.Unsupported):
            other = 0.5
        w = max(0.12, (0.94 - other) / max(1, n) - 0.03)
        a, b = env_rename(e, "tabular")[:1], env_rename(e, "tabular")[1:]
        out += [*a, Edit(e.mand[0].start, e.mand[0].end, ""), Edit(spec.inner_start, spec.inner_end, re.sub(r"X", f"p{{{w:.2f}\\\\linewidth}}", spec.inner)), *b]
        cx.did("tabularx changed to tabular with fixed column widths (the class does not work with tabularx)")
        cx.review.append("Check the column widths of the tables that used tabularx")
    return out


def commands_used(doc: Document) -> set[str]:
    return {m.name for m in doc.macros()}


def envs_used(doc: Document) -> set[str]:
    return {e.name for e in doc.envs()}


__all__ = ["Context", "Text", "commands_used", "env_rename", "envs_used", "run", "table_columns"]
