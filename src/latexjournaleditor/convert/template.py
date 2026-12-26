"""Finds out what a journal template wants by reading it.

Facts come from the class file (what is defined) and the sample article (what is
used). Each fact keeps the place it was read from, so the user can check it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..core.fsutil import read_text
from ..latex.parser import Document, Env, Macro, Math, Node, Text, parse, to_plain
from ..latex.structure import split_keys
from ..project.model import IGNORED_DIRS, Project
from .manuscript import back_kind, columns

NAME = r"([A-Za-z@]+)"
_CMD = [
    re.compile(r"\\(?:re|provide)?(?:new)?command\*?\s*\{?\s*\\" + NAME),
    re.compile(r"\\(?:g|e|x)?def\s*\\" + NAME),
    re.compile(r"\\(?:global)?\\?let\s*\\" + NAME),
    re.compile(r"\\DeclareRobustCommand\*?\s*\{?\s*\\" + NAME),
    re.compile(r"\\(?:New|Renew|Provide|Declare)(?:Expandable)?DocumentCommand\s*\{?\s*\\" + NAME),
    re.compile(r"\\cs_(?:g?set|new)\w*:\w+\s*\\" + NAME),
    re.compile(r"\\DeclareDocumentCommand\s*\\" + NAME),
]
_ENV = [
    re.compile(r"\\(?:re|provide)?newenvironment\*?\s*\{\s*([A-Za-z*@]+)\s*\}"),
    re.compile(r"\\(?:New|Renew|Provide|Declare)DocumentEnvironment\s*\{\s*([A-Za-z*@]+)\s*\}"),
    re.compile(r"\\(?:sp)?newtheorem\*?\s*\{\s*([A-Za-z*@]+)\s*\}"),
    re.compile(r"\\(?:NewEnviron|specialcomment|includecomment|excludecomment)\s*\{\s*([A-Za-z*@]+)\s*\}"),
    re.compile(r"\\def\s*\\end([A-Za-z@]+)"),
]
_REQ = re.compile(r"\\(?:RequirePackage|usepackage)(?:WithOptions)?\s*(?:\[([^\]]*)\])?\s*\{([^{}]*)\}")
_LOAD = re.compile(r"\\LoadClass(?:WithOptions)?\s*(?:\[([^\]]*)\])?\s*\{([^{}]*)\}")
_OPT = re.compile(r"\\Declare(?:Void|Bool|String)?Option(?:X|Beamer)?\*?\s*(?:<\w+>)?\s*(?:\[[^\]]*\])?\s*\{([\w-]+)\}")


@dataclass
class ClassInfo:
    name: str
    path: Path | None = None
    commands: set[str] = field(default_factory=set)
    envs: set[str] = field(default_factory=set)
    packages: dict[str, str] = field(default_factory=dict)  # name -> options
    options: set[str] = field(default_factory=set)
    theorems: set[str] = field(default_factory=set)
    bases: list[str] = field(default_factory=list)
    text: str = ""


def strip_comments(s: str) -> str:
    return re.sub(r"(?<!\\)%[^\n]*", "", s)


def read_class(path: Path | None, name: str, find: Callable[[str], Path | None] = lambda n: None) -> ClassInfo:
    """What a class defines, including the classes and local styles it loads."""
    info = ClassInfo(name, path)
    done: set[str] = set()

    def go(p: Path | None, depth: int) -> None:
        if p is None or str(p).lower() in done or depth > 5:
            return
        done.add(str(p).lower())
        t = strip_comments(read_text(p))
        info.text += t + "\n"
        for r in _CMD:
            info.commands.update(r.findall(t))
        for r in _ENV:
            info.envs.update(x.rstrip("*") if x.endswith("*") else x for x in r.findall(t))
        info.theorems.update(re.findall(r"\\(?:sp)?newtheorem\*?\s*\{\s*([A-Za-z*@]+)\s*\}", t))
        info.options.update(_OPT.findall(t))
        for opts, names in _REQ.findall(t):
            for n in split_keys(names):
                info.packages.setdefault(n, opts)
                local = p.parent / f"{n}.sty"
                if local.is_file() and (path is None or p.parent == path.parent) and n not in ("natbib",):
                    go(local, depth + 1)
        for _, n in _LOAD.findall(t):
            n = n.strip()
            if "\\" in n:
                continue
            info.bases.append(n)
            local = p.parent / f"{n}.cls"
            go(local if local.is_file() else find(f"{n}.cls"), depth + 1)

    go(path, 0)
    return info


@dataclass
class Fact:
    key: str
    value: str
    where: str = ""  # file:line
    confidence: float = 1.0
    source: str = "template"  # template | class | inferred


@dataclass
class TemplateProfile:
    root: Path
    cls: str = "article"
    options: list[str] = field(default_factory=list)
    sample: Path | None = None
    info: ClassInfo = field(default_factory=lambda: ClassInfo("article"))
    dialect: str = "plain"
    aff_cmd: str = "affil"
    columns: int = 1
    wrapper: str = ""  # "frontmatter" when the front matter is an environment
    abstract: tuple[str, str] = ("env", "abstract")
    keywords: tuple[str, str, str] = ("", "", ", ")  # env|cmd|"" , name, separator
    title_after_abstract: bool = False  # \maketitle after abstract and keywords
    maketitle: bool = True
    highlights: bool = False
    graphical_abstract: bool = False
    bib_style: str = ""
    bib_mode: str = "numeric"  # numeric | authoryear
    natbib: bool = False
    biblatex: str | None = None  # options when the template uses biblatex
    appendix: tuple[str, str] = ("cmd", "appendix")
    ack: tuple[str, str] = ("section", "Acknowledgments")  # section|cmd|env|bmhead
    back_order: list[str] = field(default_factory=list)
    bio_env: str = ""
    preamble: list[str] = field(default_factory=list)  # carried over from the sample
    publisher: list[str] = field(default_factory=list)  # commands such as \\journaltitle{...} that the class needs before the title
    sample_packages: dict[str, str] = field(default_factory=dict)
    support: list[Path] = field(default_factory=list)
    declarations: list[tuple[str, str]] = field(default_factory=list)  # (kind, title) the sample shows
    facts: list[Fact] = field(default_factory=list)
    unsure: list[str] = field(default_factory=list)

    def fact(self, key: str, default: str = "") -> str:
        return next((f.value for f in self.facts if f.key == key), default)

    def defines(self, cmd: str) -> bool:
        return cmd in self.info.commands

    def to_dict(self) -> dict:
        return {
            "class": self.cls, "options": self.options, "dialect": self.dialect, "columns": self.columns, "bibliography_style": self.bib_style,
            "citations": self.bib_mode, "facts": [f.__dict__ for f in self.facts], "unsure": self.unsure,
        }


DIALECT_NAMES = {
    "ieee-journal": "IEEE journal", "ieee-conf": "IEEE conference", "els": "Elsevier elsarticle", "cas": "Elsevier CAS", "sn": "Springer Nature",
    "llncs": "Springer LNCS", "svjour": "Springer svjour3", "acm": "ACM", "revtex": "REVTeX (APS, AIP)", "mdpi": "MDPI", "interact": "Taylor & Francis",
    "keyed": "numbered author and affiliation commands", "authblk": "authblk", "plain": "standard LaTeX",
}


def analyse(root: Path, find: Callable[[str], Path | None] = lambda n: None, sample: Path | None = None) -> TemplateProfile:
    """Analyse a template directory. ``find`` locates files in the TeX distribution."""
    root = Path(root).resolve()
    pr = TemplateProfile(root)
    proj = Project(root, sample)
    files = proj.files()
    mains = [sample] if sample else rank_samples(proj)
    classes = [p for p in files if p.suffix.lower() == ".cls"]
    doc = None
    rel = lambda p, line=0: f"{proj.rel(p)}:{line}" if line else proj.rel(p)

    def add(key: str, value: str, where: str = "", conf: float = 1.0, src: str = "template") -> None:
        pr.facts.append(Fact(key, value, where, conf, src))

    if mains:
        pr.sample = mains[0]
        from .flat import flatten

        proj.main = pr.sample
        doc = flatten(proj).doc
        m = doc.macro("documentclass")
        pr.cls = m.arg().strip()
        pr.options = split_keys(re.sub(r"%[^\n]*", "", m.opt[0].inner)) if m.opt else []
        add("Document class", pr.cls, rel(pr.sample, doc.line_of(m.start)))
        if pr.options:
            add("Class options", ", ".join(pr.options), rel(pr.sample, doc.line_of(m.start)))
        if len(mains) > 1:
            pr.unsure.append("The template has several sample articles. Used " + proj.rel(mains[0]) + "; others: " + ", ".join(proj.rel(x) for x in mains[1:6]))
    elif classes:
        best = max(classes, key=lambda p: p.stat().st_size)
        pr.cls = best.stem
        add("Document class", pr.cls, rel(best), 0.8)
        pr.unsure.append("The template has no sample article. Only the class file could be read.")
    else:
        pr.unsure.append("No document class and no sample article were found. The standard article class is used.")

    cls_file = next((p for p in classes if p.stem == pr.cls), None) or find(f"{pr.cls}.cls")
    if cls_file is None and pr.cls != "article":
        pr.unsure.append(f"The class file {pr.cls}.cls is neither in the template nor installed")
    pr.info = read_class(cls_file, pr.cls, find)
    pr.support = support_files(files, pr.info, classes, pr.sample)
    pr.columns = guess_columns(pr, doc)
    add("Columns", str(pr.columns), "", 0.9, "class")

    _dialect(pr, doc, add, rel)
    if doc is not None:
        _front(pr, doc, add, rel)
        _publisher(pr, doc, add, rel)
        _back(pr, doc, add, rel)
        _preamble(pr, doc, add, rel, files)
    else:
        _from_class_only(pr)
    _bib(pr, doc, add, rel, find)
    _limits(pr, doc, add, rel)
    return pr


def rank_samples(proj: Project) -> list[Path]:
    """The sample article, not the manual."""
    scored = []
    for k, p in enumerate(proj.mains()):
        t = proj.text(p)
        n = p.stem.lower()
        s = -k * 0.5
        s += 4 * bool(re.search(r"sample|template|article|main|manuscript|paper|bare|demo|example", n))
        s -= 6 * bool(re.search(r"doc$|guide|manual|howto|instruct|readme|usage|how-?to", n))
        s -= 5 * bool(re.search(r"compsoc|comsoc|transmag|bare_conf|supp|letter|book|proc|poster|num-names|harv", n))
        s += 2 * bool(re.search(r"\\begin\{abstract\}|\\abstract\{", t)) + 2 * ("\\author" in t or "\\Author" in t) + ("\\maketitle" in t or "frontmatter" in t)
        cls = re.search(r"^[^%\n]*\\documentclass(?:\[[^\]]*\])?\{([^}]*)\}", t, re.M)
        if cls and (proj.main.parent / f"{cls[1]}.cls" if proj.main else Path()).is_file():
            s += 3
        if cls and cls[1] in ("ltxdoc", "article") and re.search(r"\\DocInput|\\DescribeMacro", t):
            s -= 10
        scored.append((s, p))
    return [p for _, p in sorted(scored, key=lambda x: -x[0])]


def support_files(files: list[Path], info: ClassInfo, classes: list[Path], sample: Path | None) -> list[Path]:
    """Class, styles and the images the class itself uses (journal logos)."""
    exts = {".cls", ".sty", ".bst", ".clo", ".bbx", ".cbx", ".def", ".cfg", ".ldf", ".fd", ".tfm", ".pfb", ".otf", ".ttf", ".enc", ".map", ".vf"}
    out = [p for p in files if p.suffix.lower() in exts and not set(p.parts) & IGNORED_DIRS]
    code = info.text + "".join(strip_comments(read_text(p)) for p in out if p.suffix.lower() in (".sty", ".cls") and p.name.lower() not in info.text.lower())
    for p in files:
        if p.suffix.lower() in (".pdf", ".png", ".jpg", ".eps") and len(p.stem) > 2 and re.search(r"[{/]" + re.escape(p.stem) + r"(\.\w+)?\}", code):
            out.append(p)
    return out


def guess_columns(pr: TemplateProfile, doc: Document | None) -> int:
    base = columns(pr.cls, pr.options)
    if base == 2 or set(pr.options) & {"onecolumn", "manuscript", "preprint", "review", "1p", "3p"}:
        return base
    if doc is not None and any(m for m in doc.macros("twocolumn")):
        return 2
    t = pr.info.text
    if re.search(r"^\\twocolumn\s*(?:%.*)?$", t, re.M):  # on a line of its own, outside any definition
        return 2
    if re.search(r"\\(LoadClass|ExecuteOptions|PassOptionsToClass)\s*[\[{][^\]}]*\btwocolumn\b", t) and "onecolumn" not in pr.options and pr.info.name not in ("article",):
        # A class may offer two columns as an option only; then it is not the default.
        if re.search(r"\\LoadClass\s*\[[^\]]*\btwocolumn\b", t) or re.search(r"\\ExecuteOptions\s*\{[^}]*\btwocolumn\b", t):
            return 2
    return 1


def _uses(doc: Document | None, *names: str) -> Macro | None:
    return doc.macro(*names) if doc is not None else None


def _dialect(pr: TemplateProfile, doc: Document | None, add, rel) -> None:
    c, t = pr.info.commands, pr.info.text
    where, conf = pr.info.path.name if pr.info.path else "", 1.0
    author = _uses(doc, "author", "Author")
    keyed = [m for m in doc.macros("affiliation", "affil", "address", "institute", "aff", "institution", "affiliations") if m.opt] if doc is not None else []
    src = author.src if author else ""
    allsrc = "".join(m.src for m in doc.macros("author")) if doc is not None else ""
    d = ""
    named = {"elsarticle": "els", "cas-sc": "cas", "cas-dc": "cas", "acmart": "acm", "llncs": "llncs", "sn-jnl": "sn", "svjour3": "svjour", "interact": "interact", "mdpi": "mdpi"}
    if pr.cls in named:
        d, conf = named[pr.cls], 1.0 if pr.info.path else 0.7
    elif "IEEEauthorblockN" in c or pr.cls.lower().startswith("ieee"):
        d = "ieee-conf" if ("IEEEauthorblockN" in src and "journal" not in pr.options) or "conference" in pr.options else "ieee-journal"
    elif "cormark" in c or pr.cls.startswith("cas-"):
        d = "cas"
    elif "ead" in c and ("cortext" in c or "frontmatter" in pr.info.envs):
        d = "els"
    elif _uses(doc, "Author") or "AuthorNames" in c:
        d = "mdpi"
    elif "fnm" in c and "sur" in c or "\\fnm" in allsrc:
        d = "sn"
    elif "inst" in c and "institute" in c and ("authorrunning" in c or "llncs" in pr.cls):
        d = "llncs"
    elif "institute" in c and re.search(r"\\at\b", t + allsrc) and "svjour" in pr.cls:
        d = "svjour"
    elif "institution" in c and ("ccsdesc" in c or "acmart" in pr.cls):
        d = "acm"
    elif pr.cls.startswith("revtex") or "revtex" in "".join(pr.info.bases):
        d = "revtex"
    elif "\\name" in src and "\\affil" in src:
        d = "interact"
    elif keyed:
        d, conf = "keyed", 0.8
        pr.aff_cmd = keyed[0].name
        where = rel(pr.sample, doc.line_of(keyed[0].start))
    elif author is not None and author.opt and any(x in c for x in ("address", "affil", "affiliation")):
        d, conf = "keyed", 0.7
        pr.aff_cmd = next(x for x in ("affiliation", "affil", "address") if x in c)
    elif "authblk" in pr.info.packages or doc is not None and any("authblk" in m.arg() for m in doc.macros("usepackage")):
        d = "authblk"
        pr.aff_cmd = "affil"
    else:
        d, conf = "plain", 0.6
        if not pr.info.path or pr.cls not in ("article", "report"):
            pr.unsure.append("The author format of this template was not recognised. Standard LaTeX authors with numbered affiliations are used; please check them.")
    pr.dialect = d
    add("Author format", DIALECT_NAMES[d], where, conf, "class" if d not in ("keyed", "plain") else "inferred")


def _front(pr: TemplateProfile, doc: Document, add, rel) -> None:
    line = lambda n: rel(pr.sample, doc.line_of(n.start))
    if e := doc.env("frontmatter"):
        pr.wrapper = "frontmatter"
        add("Front matter", "frontmatter environment", line(e))
    abs_node: Node | None = doc.env("abstract")
    if abs_node:
        pr.abstract = ("env", "abstract")
    elif m := next((m for m in doc.macros("abstract", "abstracttext") if m.mand), None):
        abs_node = m
        pr.abstract = ("cmd", m.name)
    elif "abstract" in pr.info.commands and "abstract" not in pr.info.envs and pr.dialect in ("sn", "mdpi", "keyed"):
        pr.abstract = ("cmd", "abstract")
    if abs_node:
        add("Abstract", f"{'\\\\begin{%s}' % pr.abstract[1] if pr.abstract[0] == 'env' else chr(92) + pr.abstract[1] + '{...}'}".replace("\\\\", "\\"), line(abs_node))
    # keywords
    for n in doc.live():
        if isinstance(n, Env) and n.name.lower() in ("keyword", "keywords", "ieeekeywords"):
            pr.keywords = ("env", n.name, _kw_sep(n.body))
            add("Keywords", f"\\begin{{{n.name}}}, separated by {pr.keywords[2].strip() or 'spaces'}", line(n))
            break
        if isinstance(n, Macro) and n.name.lower() in ("keywords", "keyword") and (n.mand or n.name in pr.info.commands):
            body = n.arg()
            pr.keywords = ("cmd", n.name, _kw_sep(body))
            add("Keywords", f"\\{n.name}{{...}}, separated by {pr.keywords[2].strip() or 'spaces'}", line(n))
            break
    else:
        _kw_from_class(pr)
    mk = doc.macro("maketitle")
    pr.maketitle = mk is not None
    if mk and abs_node:
        pr.title_after_abstract = mk.start > abs_node.start
        add("Title block", "\\maketitle " + ("after" if pr.title_after_abstract else "before") + " the abstract", line(mk))
    if (e := doc.env("highlights")) or "highlights" in pr.info.envs:
        pr.highlights = True
        add("Highlights", "supported" + (" and shown in the sample" if e else ""), line(e) if e else "", 1, "template" if e else "class")
    if (e := doc.env("graphicalabstract")) or "graphicalabstract" in pr.info.envs:
        pr.graphical_abstract = True
        add("Graphical abstract", "supported" + (" and shown in the sample" if e else ""), line(e) if e else "", 1, "template" if e else "class")
    for name, label in (("cortext", "Corresponding author note"), ("corres", "Corresponding author note"), ("corresp", "Corresponding author note"), ("credit", "CRediT roles"), ("orcid", "ORCID"),
                        ("orcidlink", "ORCID"), ("markboth", "Running head"), ("titlerunning", "Running head"), ("shorttitle", "Running head"), ("ccsdesc", "ACM classification")):
        if m := doc.macro(name):
            if not any(f.key == label for f in pr.facts):
                add(label, f"\\{name}", line(m))


# Dates are left out on purpose: a made-up "received" date must not end up in a manuscript.
_NOT_PUBLISHER = {"title", "author", "authors", "abstract", "keywords", "maketitle", "address", "affil", "affiliation", "email", "corresp", "corres", "thanks", "date", "received",
                  "revised", "accepted", "markboth", "label", "input", "include", "section", "begin", "end", "subtitle", "titlerunning", "authorrunning", "orcid"}


def _publisher(pr: TemplateProfile, doc: Document, add, rel) -> None:
    """Data of the journal that the sample sets between \\begin{document} and the title."""
    if pr.dialect not in ("keyed", "plain") or not doc.document:
        return
    t = doc.macro("title")
    if t is None or t.start < doc.document.body_start:
        return
    ns = doc.document.children
    for i, n in enumerate(ns):
        if n.start >= t.start:
            break
        if not isinstance(n, Macro) or n.name not in pr.info.commands or n.name in _NOT_PUBLISHER:
            continue
        end = n.end  # the argument of a command without a known signature is a group of its own
        if not n.mand and i + 1 < len(ns) and ns[i + 1].kind == "group" and ns[i + 1].start == n.end:
            end = ns[i + 1].end
        if end > n.end or n.mand:
            pr.publisher.append(doc.text[n.start : end])
            add("Journal data", doc.text[n.start : end], rel(pr.sample, doc.line_of(n.start)))


def _kw_sep(body: str) -> str:
    if "\\sep" in body:
        return " \\sep "
    if "\\and" in body:
        return " \\and "
    if "\\cdot" in body:
        return " $\\cdot$ "
    if ";" in body:
        return "; "
    return ", "


def _kw_from_class(pr: TemplateProfile) -> None:
    i = pr.info
    fixed = {"ieee-journal": ("env", "IEEEkeywords", ", "), "ieee-conf": ("env", "IEEEkeywords", ", "), "els": ("env", "keyword", " \\sep "),
             "cas": ("env", "keywords", " \\sep "), "sn": ("cmd", "keywords", ", "), "llncs": ("cmd", "keywords", " \\and "), "svjour": ("cmd", "keywords", " \\and "),
             "acm": ("cmd", "keywords", ", "), "mdpi": ("cmd", "keyword", "; "), "interact": ("env", "keywords", "; ")}
    if pr.dialect in fixed:
        pr.keywords = fixed[pr.dialect]
    elif "keywords" in i.envs:
        pr.keywords = ("env", "keywords", ", ")
    elif "keywords" in i.commands:
        pr.keywords = ("cmd", "keywords", ", ")
    elif "keyword" in i.envs:
        pr.keywords = ("env", "keyword", ", ")


def _from_class_only(pr: TemplateProfile) -> None:
    _kw_from_class(pr)
    d = pr.dialect
    if d == "els":
        pr.wrapper, pr.maketitle = "frontmatter", False
    pr.title_after_abstract = d in ("cas", "sn", "acm", "revtex")
    if d in ("sn", "mdpi"):
        pr.abstract = ("cmd", "abstract")
    pr.highlights = "highlights" in pr.info.envs
    pr.graphical_abstract = "graphicalabstract" in pr.info.envs
    pr.ack = default_ack(pr)
    pr.back_order = default_order(pr)
    if d == "sn":
        pr.appendix = ("env", "appendices")
    if d.startswith("ieee"):
        pr.appendix = ("cmd", "appendices")


def default_ack(pr: TemplateProfile) -> tuple[str, str]:
    d, e = pr.dialect, pr.info.envs
    if d.startswith("ieee"):
        return ("section", "Acknowledgment")
    if d == "acm":
        return ("env", "acks")
    if d == "sn":
        return ("cmd", "bmhead")
    if d in ("revtex", "svjour"):
        return ("env", "acknowledgments" if d == "revtex" else "acknowledgements")
    if d == "mdpi":
        return ("cmd", "acknowledgments")
    for n in ("acknowledgements", "acknowledgments", "acks"):
        if n in e:
            return ("env", n)
    return ("section", "Acknowledgements" if d in ("els", "cas") else "Acknowledgments")


def default_order(pr: TemplateProfile) -> list[str]:
    if pr.dialect == "sn":
        return ["back", "appendix", "bib", "bio"]
    if pr.dialect in ("els", "cas", "revtex"):
        return ["back", "appendix", "bib", "bio"]
    if pr.dialect in ("acm", "llncs"):
        return ["back", "bib", "appendix", "bio"]
    return ["appendix", "back", "bib", "bio"]


def _back(pr: TemplateProfile, doc: Document, add, rel) -> None:
    line = lambda n: rel(pr.sample, doc.line_of(n.start))
    order: list[tuple[int, str]] = []
    pr.ack = default_ack(pr)
    body_start = doc.document.body_start if doc.document else 0
    for n in doc.live():
        if n.start < body_start:
            continue
        if isinstance(n, Macro):
            if n.name in ("appendix", "appendices"):
                pr.appendix = ("cmd", n.name)
                order.append((n.start, "appendix"))
                add("Appendix", f"\\{n.name}", line(n))
            elif n.name in ("bibliography", "printbibliography"):
                order.append((n.start, "bib"))
            elif n.name in ("section", "subsection", "subsubsection", "paragraph", "bmhead") and n.mand:
                title = " ".join(to_plain(n.mand[-1].children).split())
                k = back_kind(title)
                if k == "acknowledgments":
                    pr.ack = ("cmd", "bmhead") if n.name == "bmhead" else ("section", title.rstrip("."))
                    order.append((n.start, "back"))
                    add("Acknowledgment", f"\\{n.name}{'*' if n.star else ''}{{{title}}}", line(n))
                elif k:
                    pr.declarations.append((k, title))
                    add("Declaration", title, line(n))
            elif n.name in ("ack", "acknowledgments", "acknowledgements", "funding", "authorcontributions", "conflictsofinterest", "dataavailability", "institutionalreview",
                            "informedconsent", "printcredits"):
                k = {"ack": "acknowledgments", "acknowledgements": "acknowledgments", "authorcontributions": "credit", "conflictsofinterest": "conflict", "dataavailability": "data",
                     "institutionalreview": "ethics", "informedconsent": "ethics", "printcredits": "credit"}.get(n.name, n.name)
                if k == "acknowledgments":
                    pr.ack = ("cmd", n.name)
                    order.append((n.start, "back"))
                else:
                    pr.declarations.append((k, f"\\{n.name}"))
                add("Declaration" if k != "acknowledgments" else "Acknowledgment", f"\\{n.name}", line(n))
            elif n.name == "bio":
                pr.bio_env = "bio"
        elif isinstance(n, Env):
            if n.name in ("appendices",):
                pr.appendix = ("env", n.name)
                order.append((n.start, "appendix"))
                add("Appendix", "\\begin{appendices}", line(n))
            elif n.name in ("acks", "acknowledgements", "acknowledgments", "acknowledgement", "ack"):
                pr.ack = ("env", n.name)
                order.append((n.start, "back"))
                add("Acknowledgment", f"\\begin{{{n.name}}}", line(n))
            elif n.name == "thebibliography":
                order.append((n.start, "bib"))
            elif n.name in ("IEEEbiography", "IEEEbiographynophoto"):
                pr.bio_env = "IEEEbiography"
                order.append((n.start, "bio"))
                add("Author biographies", f"\\begin{{{n.name}}}", line(n))
    if not pr.bio_env and "IEEEbiography" in pr.info.envs | pr.info.commands and pr.dialect == "ieee-journal":
        pr.bio_env = "IEEEbiography"
    seen: list[str] = []
    for _, k in sorted(order):
        if k not in seen:
            seen.append(k)
    dflt = default_order(pr)
    for k in dflt:
        if k not in seen:
            # insert next to its neighbour in the default order
            i = dflt.index(k)
            prev = next((x for x in reversed(dflt[:i]) if x in seen), None)
            seen.insert(seen.index(prev) + 1 if prev else 0, k)
    pr.back_order = seen
    add("Order after the text", ", ".join({"back": "acknowledgments and declarations", "bib": "references", "appendix": "appendix", "bio": "biographies"}[k] for k in seen), "", 0.8, "inferred")


_NEEDED = {"authblk", "geometry", "fontspec", "orcidlink"}


def _preamble(pr: TemplateProfile, doc: Document, add, rel, files: list[Path]) -> None:
    """Keep what formats the article; leave out what only serves the sample text."""
    local = {p.stem for p in files if p.suffix.lower() == ".sty"}
    line = lambda n: rel(pr.sample, doc.line_of(n.start))
    end = doc.document.start if doc.document else len(doc.text)
    for n in doc.children:
        if n.start >= end or not isinstance(n, Macro):
            continue
        if n.name == "usepackage" and n.mand:
            opts = n.opt[0].inner if n.opt and n.opt[0].start < n.mand[0].start else ""
            for k in split_keys(n.arg()):
                pr.sample_packages[k] = " ".join(opts.split())
                if k in local or k in _NEEDED or k != "amsfonts" and re.search(r"font|times|newtx|palatino|helvet|mathptmx", k):
                    pr.preamble.append(f"\\usepackage{'[' + ' '.join(opts.split()) + ']' if opts else ''}{{{k}}}")
                    add("Template package", k, line(n))
        elif n.name in ("journal", "biboptions", "geometry", "linespread", "bibpunct", "setcitestyle", "raggedbottom", "jyear", "doublespacing", "onehalfspacing"):
            if n.name == "journal":
                add("Journal name field", n.src, line(n))
            else:
                src = n.src
                if not n.mand and n.name not in ("raggedbottom", "doublespacing", "onehalfspacing"):
                    continue
                pr.preamble.append(src)
                add("Template setting", src, line(n))
        elif n.name in ("newcommand", "providecommand", "def") and (x := re.match(r"\\(?:new|provide)command\*?\s*\{?\s*\\([A-Za-z]+)", n.src)) and x[1] not in pr.info.commands and re.search(r"\\" + x[1] + r"(?![A-Za-z@])", pr.info.text):
            pr.preamble.append(n.src)  # the class uses it but leaves the definition to the article
            add("Command that the class needs", n.src, line(n))
        elif n.name in ("theoremstyle", "newtheorem"):
            continue
    if pr.sample_packages:
        add("Packages in the sample", ", ".join(pr.sample_packages), "", 1.0)


_AY = re.compile(r"harv|author-?year|authoryear|apa|names?$|names\b|chicago|-basic|aps$|agsm|dcu|plainnat|abbrvnat|unsrtnat|authordate", re.I)


def _bib(pr: TemplateProfile, doc: Document | None, add, rel, find) -> None:
    i = pr.info
    pr.natbib = "natbib" in i.packages or "natbib" in pr.sample_packages
    if "biblatex" in pr.sample_packages:
        pr.biblatex = pr.sample_packages["biblatex"]
        m = re.search(r"style\s*=\s*([\w-]+)", pr.biblatex)
        pr.bib_style = m[1] if m else "numeric"
        pr.bib_mode = "authoryear" if re.search(r"author|apa|chicago", pr.bib_style) else "numeric"
        add("Bibliography", f"biblatex, style {pr.bib_style}")
        return
    where = ""
    if m := _uses(doc, "bibliographystyle"):
        pr.bib_style = m.arg().strip()
        where = rel(pr.sample, doc.line_of(m.start))
    class_sets = re.search(r"\\bibliographystyle\s*\{", i.text) is not None
    if not pr.bib_style:
        local = sorted(p.stem for p in pr.support if p.suffix.lower() == ".bst")
        fixed = {"ieee-journal": "IEEEtran", "ieee-conf": "IEEEtran", "els": "elsarticle-num", "cas": "cas-model2-names", "llncs": "splncs04", "svjour": "spmpsci",
                 "acm": "ACM-Reference-Format", "revtex": "", "mdpi": "", "sn": ""}
        if pr.dialect in fixed:
            pr.bib_style = fixed[pr.dialect]
        elif local and not class_sets:
            pr.bib_style = local[0]
            if len(local) > 1:
                pr.unsure.append("The sample does not name a bibliography style. Used " + local[0] + "; also available: " + ", ".join(local[1:]))
        elif not class_sets:
            pr.bib_style = "plain"
            pr.unsure.append("The template does not show a bibliography style. Used plain.")
    opts = " ".join(pr.options)
    nat = pr.sample_packages.get("natbib", i.packages.get("natbib", ""))
    if re.search(r"\b(number|numbers|numeric|num|super)\b|-num\b", opts + " " + nat):
        pr.bib_mode = "numeric"
    elif re.search(r"authoryear|author-year|-ay\b|-apa|-basic|-chicago", opts) or "authoryear" in nat or _AY.search(pr.bib_style) and "num" not in pr.bib_style and pr.bib_style != "ACM-Reference-Format":
        pr.bib_mode = "authoryear"
    elif pr.dialect == "sn" and re.search(r"-num|mathphys|vancouver|nature|aps", opts):
        pr.bib_mode = "numeric"
    add("Bibliography", (pr.bib_style or "set by the class") + (", author and year" if pr.bib_mode == "authoryear" else ", numbered"), where, 0.9 if where else 0.7, "template" if where else "class")


def _limits(pr: TemplateProfile, doc: Document | None, add, rel) -> None:
    """Limits written in the sample text, for example "abstract of no more than 250 words"."""
    if doc is None:
        return
    pats = [
        ("Abstract length", r"abstract[^.]{0,80}?(?:no more than|not exceed|at most|up to|maximum of|max\.?|less than|limited to|within|about|approximately)\s+(\d{2,3})\s+words"),
        ("Abstract length", r"(?:no more than|at most|up to|maximum of|limited to|about)\s+(\d{2,3})\s+words[^.]{0,40}abstract"),
        ("Number of keywords", r"(\d{1,2}\s*(?:to|--?|–)\s*\d{1,2}|\w+ to \w+)\s+(?:pertinent\s+)?key\s?words"),
        ("Number of highlights", r"(\d\s*(?:to|--?|–)\s*\d)\s+(?:bullet points|highlights)"),
    ]
    text = doc.text
    for key, p in pats:
        if any(f.key == key for f in pr.facts):
            continue
        if m := re.search(p, text, re.I):
            add(key, m[1], rel(pr.sample, doc.line_of(m.start())), 0.7)


__all__ = ["ClassInfo", "Fact", "TemplateProfile", "analyse", "read_class", "parse", "Math", "Text"]
