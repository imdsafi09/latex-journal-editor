"""Reads a manuscript of any supported publisher into neutral parts.

Every part keeps the author's own LaTeX. Nothing is rephrased here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..latex import specs
from ..latex.parser import Arg, Comment, Document, Env, Group, Macro, Math, Node, Par, Text, parse, to_plain
from ..latex.structure import split_keys
from ..project.model import Project
from .flat import Flat, flatten


@dataclass
class Affiliation:
    id: str
    text: str = ""  # LaTeX, one line
    fields: dict[str, str] = field(default_factory=dict)  # organization, department, address, city, postcode, state, country

    def line(self) -> str:
        """All parts as one line, in the usual postal order."""
        if self.text:
            return self.text
        f = self.fields
        city = " ".join(x for x in (f.get("postcode"), f.get("city")) if x)
        return ", ".join(x for x in (f.get("department"), f.get("organization"), f.get("address"), city, f.get("state"), f.get("country")) if x)


@dataclass
class Author:
    name: str  # LaTeX
    given: str = ""
    surname: str = ""
    affs: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    corresponding: bool = False
    orcid: str = ""
    url: str = ""
    membership: str = ""
    credit: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def plain(self) -> str:
        return " ".join(to_plain(self.name).split())

    def split(self) -> tuple[str, str]:
        """(given, surname). Particles such as "van der" stay with the surname."""
        if self.surname:
            return self.given, self.surname
        parts = [p for p in re.split(r"(?<!\\)(?:~|\s)+", self.name.strip()) if p]
        if len(parts) < 2:
            return "", self.name.strip()
        i = len(parts) - 1
        if parts[i].rstrip(".").lower() in ("jr", "sr", "ii", "iii", "iv") and i > 1:
            i -= 1
        # "\L ukasz" is one word written with a space
        while i > 1 and re.search(r"\\[A-Za-z]+$", parts[i - 1]):
            i -= 1
        while i > 1 and parts[i - 1].lower() in ("van", "von", "der", "den", "de", "del", "della", "di", "da", "dos", "la", "le", "ter", "ten", "bin", "al"):
            i -= 1
        return " ".join(parts[:i]), " ".join(parts[i:])


@dataclass
class BackSection:
    kind: str
    title: str
    text: str


@dataclass
class Bio:
    name: str
    text: str
    photo: str = ""


@dataclass
class Dropped:
    what: str
    text: str
    why: str


@dataclass
class Manuscript:
    root: Path
    main: Path
    flat: Flat
    cls: str = ""
    cls_options: list[str] = field(default_factory=list)
    title: str = ""
    short_title: str = ""
    title_notes: list[str] = field(default_factory=list)
    authors: list[Author] = field(default_factory=list)
    affiliations: list[Affiliation] = field(default_factory=list)
    abstract: str = ""
    keywords: list[str] = field(default_factory=list)
    highlights: list[str] = field(default_factory=list)
    graphical_abstract: str = ""
    funding: list[str] = field(default_factory=list)
    packages: list[tuple[str, str, str]] = field(default_factory=list)  # name, options, source text
    preamble: list[tuple[str, str]] = field(default_factory=list)  # (kind, source text) in order
    body: str = ""
    appendix: str = ""
    back: list[BackSection] = field(default_factory=list)
    bios: list[Bio] = field(default_factory=list)
    bib_files: list[str] = field(default_factory=list)
    bib_style: str = ""
    bib_inline: str = ""
    biblatex: bool = False
    biblatex_options: str = ""
    dropped: list[Dropped] = field(default_factory=list)
    unsure: list[str] = field(default_factory=list)
    two_column: bool = False

    @property
    def doc(self) -> Document:
        return self.flat.doc


BACK = [
    ("acknowledgments", r"acknowledge?ments?"),
    ("credit", r"credit\b.*|author(s'?|ship|'s)?\s+contributions?( statement)?|contributions? of (the )?authors"),
    ("conflict", r"(declaration of )?(competing|conflicts? of|conflicting) interests?.*|declaration of (competing )?interests?|conflicts? of interests?|disclosure( statement)?|declarations?"),
    ("data", r"data (and (code|materials?) )?(availability|accessibility)( statement)?|availability of data.*"),
    ("code", r"code availability( statement)?|software availability"),
    ("funding", r"funding( (statement|information|sources?))?|financial (support|disclosure)"),
    ("ethics", r"ethic(s|al).*|(informed )?consent.*|institutional review board.*"),
    ("ai", r"declaration of (the use of )?generative ai.*|use of (generative )?ai.*"),
    ("supplementary", r"supplementary (materials?|information|data)|supporting information"),
    ("abbreviations", r"abbreviations"),
]


def back_kind(title: str) -> str:
    t = " ".join(to_plain(title).lower().replace("’", "'").split()).strip(" .:")
    return next((k for k, p in BACK if re.fullmatch(p, t)), "")


# Commands and environments of the front matter, whoever publishes it.
FRONT_DROP = {
    "maketitle": "", "IEEEpeerreviewmaketitle": "", "IEEEdisplaynontitleabstractindextext": "", "IEEEoverridecommandlockouts": "", "mainmatter": "",
    "frontmatter": "", "backmatter": "", "printcredits": "", "tableofcontents": "", "linenumbers": "line numbers", "balance": "column balancing",
    "flushend": "column balancing", "raggedbottom": "layout", "flushbottom": "layout", "journal": "journal name", "jyear": "journal data",
    "IEEEpubid": "journal data", "IEEEpubidadjcol": "", "acmJournal": "journal data", "acmVolume": "journal data", "acmNumber": "journal data",
    "acmArticle": "journal data", "acmMonth": "journal data", "acmYear": "journal data", "acmDOI": "journal data", "acmISBN": "journal data",
    "acmConference": "journal data", "acmBooktitle": "journal data", "acmPrice": "journal data", "setcopyright": "journal data", "copyrightyear": "journal data",
    "received": "submission dates", "revised": "submission dates", "accepted": "submission dates", "date": "date", "pagestyle": "layout",
    "thispagestyle": "layout", "IEEEraisesectionheading": "", "ccsdesc": "ACM classification", "firstpage": "journal data",
    "authorrunning": "running head", "titlerunning": "running head", "shortauthors": "running head", "pubyear": "journal data", "copyrightnotice": "journal data",
    "dochead": "journal data", "doublespacing": "layout", "onehalfspacing": "layout", "singlespacing": "layout", "IEEEaftertitletext": "layout",
}
LAYOUT_CMDS = {"geometry", "linespread", "setlength", "addtolength", "pagestyle", "titleformat", "titlespacing", "captionsetup", "fancyhf", "fancyhead", "fancyfoot",
               "lhead", "rhead", "chead", "lfoot", "cfoot", "rfoot", "baselinestretch", "bibpunct", "setcitestyle", "biboptions", "bibliographystyle", "IEEEoverridecommandlockouts",
               "raggedbottom", "doublespacing", "onehalfspacing", "modulolinenumbers", "linenumbers", "overrideIEEEmargins", "markboth"}


def _args_after(ns: list[Node], i: int) -> tuple[list[Node], int]:
    """Groups that directly follow node ``i`` (for commands without a spec)."""
    out, j = [], i + 1
    while j < len(ns):
        if isinstance(ns[j], Group):
            out.append(ns[j])
            j += 1
        elif isinstance(ns[j], Text) and not ns[j].src.strip() and j + 1 < len(ns) and isinstance(ns[j + 1], Group):
            j += 1
        else:
            break
    return out, j


def oneline(s: str) -> str:
    s = re.sub(r"(?<!\\)%[^\n]*\n\s*", "", s)
    return " ".join(s.split())


def _strip(s: str) -> str:
    """Trim white space and separators around a name or address."""
    s = re.sub(r"(?<!\\)%[^\n]*(\n|$)", " ", s)
    s = re.sub(r"^(\\\\|\\quad|\\qquad|\\and\b|\\hspace\*?\{[^}]*\}|\\vspace\*?\{[^}]*\}|\\normalsize|\\small|\\large|\\footnotesize|[\s,;~&])+", "", s)
    s = re.sub(r"(\\\\(\[[^\]]*\])?|\\quad|\\qquad|\\and|\\hspace\*?\{[^}]*\}|\\vspace\*?\{[^}]*\}|[\s,;~&])+$", "", s)
    return oneline(s)


_MARKS = re.compile(r"[a-z0-9]+|\*|\\dagger|\\ddagger|\\dag|\\ddag|\\S|†|‡", re.I)


def _marks_of(n: Node) -> list[str] | None:
    """Marks from $^{1,*}$, \\textsuperscript{a}, \\inst{1}, \\IEEEauthorrefmark{1}. None if it is not a mark."""
    if isinstance(n, Math):
        m = re.fullmatch(r"\s*(?:\{\})?\s*\^\s*(\{(.*)\}|(\S))\s*", n.inner, re.S)
        if not m:
            return None
        s = m[2] if m[2] is not None else m[3]
    elif isinstance(n, Macro) and n.name in ("textsuperscript", "inst", "IEEEauthorrefmark", "authormark", "authorref") and n.mand:
        s = n.arg()
    else:
        return None
    s = re.sub(r"\\(textsuperscript|text|mathrm|rm|bf|textbf|ast|star)\b", lambda k: "*" if k[1] in ("ast", "star") else "", s)
    return [x for x in _MARKS.findall(s)]


def split_names(nodes: list[Node], text: str) -> list[tuple[str, list[str], list[Macro]]]:
    """Split "A$^1$, B$^2$ and C" into (name, marks, attached macros)."""
    out: list[tuple[str, list[str], list[Macro]]] = []
    buf, marks, extra = [], [], []

    def flush() -> None:
        nonlocal buf, marks, extra
        name = re.sub(r"(?<!\\)~", " ", _strip("".join(buf)))
        if name and re.search(r"[^\W\d_]", to_plain(name)):
            out.append((name, marks, extra))
        elif out and (marks or extra):
            out[-1][1].extend(marks)
            out[-1][2].extend(extra)
        buf, marks, extra = [], [], []

    before = False  # "$^1$A, $^2$B": the marks stand before the names

    def after_comma() -> bool:
        """"A. One,$^1$" and "A. One,~\\IEEEmembership{...}": what follows the comma still belongs to the name before it."""
        nonlocal before
        if "".join(buf).strip(" ~\n\t"):
            return False
        before = before or not out
        return not before

    for n in nodes:
        mk = _marks_of(n)
        if mk is not None:
            (out[-1][1] if after_comma() else marks).extend(mk)
        elif isinstance(n, Macro) and n.name in ("and", "And", "AND", "\\", "newline", "quad", "qquad"):
            flush()
        elif isinstance(n, Macro) and n.name in ("thanks", "IEEEmembership", "orcidlink", "orcidID", "orcid", "orcidicon", "corref", "fnref", "email", "footnote",
                                                 "fnmark", "cormark", "IEEEcompsocitemizethanks", "href", "tnoteref", "IEEEcompsocthanksitem", "footnotemark"):
            (out[-1][2] if after_comma() else extra).append(n)
        elif isinstance(n, Comment):
            continue
        elif isinstance(n, Text):
            for part in re.split(r"(,|;|(?<![^\s~])and(?=[\s~]|$)|(?<!\\)&)", n.src):
                if part in (",", ";", "and", "&"):
                    # "Smith, Jr." and "Smith, Member, IEEE" are not new authors
                    flush()
                elif re.fullmatch(r"\s*(Jr|Sr|II|III|IV)\.?\s*", part) and out and not buf:
                    a = out[-1]
                    out[-1] = (a[0] + ", " + part.strip(), a[1], a[2])
                elif re.fullmatch(r"\s*\*\s*", part):
                    marks.append("*")
                else:
                    buf.append(part)
        elif isinstance(n, Par):
            buf.append(" ")
        else:
            buf.append(n.src)
    flush()
    return [(a, m, e) for a, m, e in out if not re.fullmatch(r"(Senior |Student |Graduate Student |Life )?(Member|Fellow)|IEEE", to_plain(a).strip())]


def split_affils(nodes: list[Node]) -> list[tuple[str, str]]:
    """Split "$^1$ Dept A \\\\ $^2$ Dept B" into (mark, text)."""
    out: list[tuple[str, str]] = []
    mark, buf = "", []

    def flush() -> None:
        t = _strip("".join(buf))
        if t:
            out.append((mark, t))

    for n in nodes:
        mk = _marks_of(n)
        if mk:
            flush()
            mark, buf = mk[0], []
        elif isinstance(n, Macro) and n.name in ("and", "And"):
            flush()
            mark, buf = "", []
        elif isinstance(n, Comment):
            continue
        else:
            buf.append(n.src)
    flush()
    return out


_EMAIL = re.compile(r"[\w.+\-\\]+@[\w\-]+(?:\.[\w\-]+)+")
_EMAIL_GROUP = re.compile(r"\\?\{([^{}@]+?)\\?\}@([\w\-]+(?:\.[\w\-]+)+)")


def emails_in(s: str) -> list[str]:
    s = re.sub(r"\\(texttt|url|href|email|emph|small)\b", "", s)
    out = [f"{u.strip()}@{m[2]}" for m in _EMAIL_GROUP.finditer(s) for u in re.split(r"[,;]", m[1]) if u.strip()]
    rest = _EMAIL_GROUP.sub("", s)
    return out + [e.rstrip(".") for e in _EMAIL.findall(rest)]


def _orcid(s: str) -> str:
    m = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", s)
    return m[0] if m else ""


def _norm(s: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", to_plain(s).lower()) if c.isalpha())


def assign_emails(authors: list[Author], emails: list[str]) -> list[str]:
    """Give each address to the author whose name it contains; return the rest."""
    left = []
    for e in emails:
        user = _norm(e.split("@")[0])
        best = None
        for a in authors:
            g, s = a.split()
            s, g = _norm(s), _norm(g)
            alt = s.replace("ue", "u").replace("oe", "o").replace("ae", "a")
            u2 = user.replace("ue", "u").replace("oe", "o").replace("ae", "a")
            if len(s) > 1 and (s in user or alt in u2):
                best = a
                break
            if len(g) > 2 and g.split(" ")[0] in user and best is None:
                best = a
        if best and e not in best.emails:
            best.emails.append(e)
        elif not best:
            left.append(e)
    if left and len(left) == len(authors) == len(emails):
        for a, e in zip(authors, left, strict=True):
            a.emails.append(e)
        return []
    if len(authors) == 1 and left:
        authors[0].emails += left
        return []
    return left


class Reader:
    def __init__(self, proj: Project):
        self.p = proj
        self.flat = flatten(proj)
        self.doc = self.flat.doc
        self.t = self.doc.text
        self.ms = Manuscript(proj.root, proj.main, self.flat)
        self.used: set[int] = set()  # ids of nodes that were extracted
        self.aff_by_text: dict[str, str] = {}

    def read(self) -> Manuscript:
        ms, doc = self.ms, self.doc
        if m := doc.macro("documentclass"):
            ms.cls = m.arg().strip()
            ms.cls_options = split_keys(m.opt[0].inner) if m.opt else []
            self.use(m)
        ms.two_column = columns(ms.cls, ms.cls_options) == 2
        self.top = self._top_nodes()
        self._title()
        self._authors()
        self._abstract()
        self._keywords()
        self._extras()
        self._bibliography()
        self._bios()
        self._preamble()
        self._body()
        self._finish()
        return ms

    # -- helpers ------------------------------------------------------------
    def use(self, n: Node | None) -> None:
        if n is not None:
            self.used.add(id(n))

    def _top_nodes(self) -> list[Node]:
        """Nodes at document level, looking through frontmatter-like wrappers."""
        out: list[Node] = []

        def go(ns: list[Node]) -> None:
            for n in ns:
                if isinstance(n, Env) and n.name in ("document", "frontmatter", "titlepage", "backmatter"):
                    skip = {id(a) for a in n.args}
                    go([c for c in n.children if id(c) not in skip])
                elif isinstance(n, Macro) and n.name in ("IEEEtitleabstractindextext", "IEEEcompsoctitleabstractindextext", "twocolumn", "abstracts") and (n.args):
                    self.use(n)
                    go([c for a in n.args for c in a.children])
                else:
                    out.append(n)

        go(self.doc.children)
        return out

    def find(self, *names: str) -> list[Macro]:
        return [n for n in self.top if isinstance(n, Macro) and n.name in names]

    def group_after(self, n: Macro) -> str:
        """Argument of a command, also when the parser has no spec for it."""
        if n.mand:
            return n.mand[-1].inner
        ns = n.parent.children if n.parent else self.top
        if n in ns:
            gs, _ = _args_after(ns, ns.index(n))
            if gs:
                for g in gs:
                    self.use(g)
                return gs[0].inner
        return ""

    def drop(self, what: str, text: str, why: str) -> None:
        self.ms.dropped.append(Dropped(what, oneline(text)[:2000], why))

    # -- title -------------------------------------------------------------
    def _title(self) -> None:
        ms = self.ms
        for m in self.find("title", "Title"):
            self.use(m)
            if not m.mand:
                continue
            a = m.mand[0]
            text = []
            for c in a.children:
                if isinstance(c, Macro) and c.name in ("thanks", "footnote"):
                    ms.title_notes.append(oneline(c.arg()))
                elif isinstance(c, Macro) and c.name in ("tnoteref", "corref", "tmark", "titlenote"):
                    continue
                elif isinstance(c, Macro) and c.name in ("\\", "newline", "LARGE", "Large", "bf", "bfseries", "huge", "Huge", "linebreak"):
                    text.append(" " if c.name in ("\\", "newline", "linebreak") else "")
                elif isinstance(c, Comment):
                    continue
                else:
                    text.append(c.src)
            ms.title = oneline("".join(text))
            if m.opt and m.opt[0].start < a.start:
                s = m.opt[0].inner.strip()
                ms.short_title = s.split("=", 1)[1] if re.match(r"mode\s*=", s) and "title" not in s else ("" if re.match(r"\w+\s*=", s) else s)
        for m in self.find("shorttitle", "titlerunning", "runningtitle"):
            ms.short_title = oneline(self.group_after(m)) or ms.short_title
            self.use(m)
        for m in self.find("tnotetext", "titlenote", "subtitle"):
            t = oneline(self.group_after(m))
            self.use(m)
            if m.name == "subtitle" and t:
                ms.title = f"{ms.title}: {t}"
            elif t:
                ms.title_notes.append(t)
        for m in self.find("shortauthors", "authorrunning", "runningauthor"):
            self.group_after(m)
            self.use(m)
        for m in self.find("markboth", "markright"):
            self.use(m)
            self.drop("Running head", " | ".join(a.inner for a in m.mand), "belongs to the previous journal")

    # -- authors -----------------------------------------------------------
    def aff(self, text: str = "", fields: dict[str, str] | None = None, key: str = "") -> str:
        """Register an affiliation, return its id. Equal ones are shared."""
        norm = _norm(text or " ".join((fields or {}).values()))
        if not key and norm in self.aff_by_text:
            return self.aff_by_text[norm]
        k = key or str(len(self.ms.affiliations) + 1)
        while not key and any(a.id == k for a in self.ms.affiliations):
            k = str(int(k) + 1)
        self.ms.affiliations.append(Affiliation(k, text, fields or {}))
        self.aff_by_text[norm] = k
        return k

    def _authors(self) -> None:
        ms = self.ms
        if mdpi := self.find("Author"):
            self._superscript(mdpi[0], self.find("address"))
            for m in self.find("corres"):
                self.use(m)
                for a in ms.authors:
                    a.corresponding = a.corresponding or "*" in a.notes
                self._leftover_emails(emails_in(m.arg()), corresponding=True)
            for m in self.find("AuthorNames", "AuthorCitation", "firstnote", "secondnote"):
                self.use(m)
            return self._clean_marks()
        authors = self.find("author")
        if not authors:
            return
        if any(isinstance(n, Macro) and n.name == "IEEEauthorblockN" for m in authors for n in m.walk()):
            return self._ieee_blocks(authors[0])
        keyed = [m for m in self.find("affiliation", "affil", "address") if m.opt and m.opt[0].start < m.mand[0].start]
        if len(authors) > 1 or keyed or any(m.opt for m in authors) and self.find("affiliation", "affil", "address"):
            return self._sequence()
        self._single(authors[0])

    def _aff_from(self, m: Macro, key: str = "") -> str:
        """Affiliation from \\affiliation{organization={..}}, \\orgname{..}, \\institution{..} or plain text."""
        arg = m.mand[-1] if m.mand else None
        if arg is None:
            return ""
        s = arg.inner
        fields: dict[str, str] = {}
        if re.match(r"\s*(?:%[^\n]*\n\s*)*(organization|addressline|city|country|postcode|state)\s*=", s):
            for k, v in parse_kv(s):
                k = {"addressline": "address", "zip": "postcode"}.get(k, k)
                if v.strip():
                    fields[k] = (fields[k] + ", " if k in fields else "") + oneline(v)
        else:
            names = {"orgdiv": "department", "orgname": "organization", "street": "address", "city": "city", "postcode": "postcode", "state": "state",
                     "country": "country", "institution": "organization", "department": "department", "streetaddress": "address", "position": "position"}
            for n in arg.walk():
                if isinstance(n, Macro) and n.name in names:
                    v = n.arg() if n.mand else ""
                    if not n.mand and n.parent:
                        gs, _ = _args_after(n.parent.children, n.parent.children.index(n))
                        v = gs[0].inner if gs else ""
                    if v.strip():
                        k = names[n.name]
                        fields[k] = (fields[k] + ", " if k in fields else "") + oneline(v)
        if fields:
            return self.aff(fields=fields, key=key)
        text = _strip("".join(c.src for c in arg.children if not (isinstance(c, Macro) and c.name in ("email", "ead", "url")) and _marks_of(c) is None))
        for e in arg.children:
            if isinstance(e, Macro) and e.name in ("email", "ead"):
                self._leftover_emails(emails_in(e.src))
        return self.aff(text, key=key) if text else ""

    def _sequence(self) -> None:
        """\\author commands followed by their data: elsarticle, cas, sn-jnl, authblk, acmart, REVTeX, Wiley, OUP."""
        ms = self.ms
        cur: Author | None = None
        since: list[Author] = []  # authors waiting for an unkeyed affiliation
        after_aff = False
        cor_ids: set[str] = set()
        fn_text: dict[str, str] = {}
        fn_refs: list[tuple[Author, str]] = []
        ns = self.top
        for i, n in enumerate(ns):
            if not isinstance(n, Macro):
                if cur and isinstance(n, Text) and (k := re.match(r"\s*\[([^\]]*)\]", n.src)) and isinstance(ns[i - 1], Macro) and ns[i - 1].name == "author":
                    self._cas_keys(cur, k[1])
                    self.use(n)
                continue
            if n.name == "author" and n.mand:
                self.use(n)
                if after_aff:
                    since, after_aff = [], False
                arg = n.mand[0]
                marks = split_keys(n.opt[0].inner) if n.opt and n.opt[0].start < arg.start else []
                given = next((x.arg() for x in arg.walk() if isinstance(x, Macro) and x.name == "fnm"), "")
                sur = " ".join(x.arg() for x in arg.walk() if isinstance(x, Macro) and x.name in ("spfx", "sur"))
                group = split_names(arg.children, arg.inner) if not sur else [(f"{given} {sur}", [], [])]
                for name, mk, extra in group:
                    cur = Author(name, given, sur)
                    cur.corresponding = n.star
                    for a in marks + mk:
                        if a in ("*", r"\ast"):
                            cur.corresponding = True
                        elif a:
                            cur.affs.append(a)
                    for x in extra:
                        if x.name == "corref":
                            cor_ids |= set(split_keys(x.arg()))
                            cur.corresponding = True
                        elif x.name in ("fnref",):
                            fn_refs += [(cur, k) for k in split_keys(x.arg())]
                        elif x.name in ("orcidlink", "orcid", "orcidID", "orcidicon"):
                            cur.orcid = _orcid(x.src)
                        elif x.name in ("thanks", "footnote"):
                            self._note(x.arg(), [cur])
                    ms.authors.append(cur)
                    since.append(cur)
                # cas-sc: \author[1]{Name}[orcid=...] parsed as a sibling text
                if i + 1 < len(ns) and isinstance(ns[i + 1], Text) and (k := re.match(r"\s*\[([^\]]*)\]", ns[i + 1].src)):
                    self._cas_keys(cur, k[1])
                    self.use(ns[i + 1])
            elif n.name in ("affiliation", "affil", "address", "institute") and n.mand and ms.authors:
                self.use(n)
                key = n.opt[0].inner.strip() if n.opt and n.opt[0].start < n.mand[-1].start else ""
                if key:
                    self._aff_from(n, key)
                else:
                    k = self._aff_from(n)
                    acm = "\\institution" in n.src
                    for a in ([cur] if acm else since):
                        if a and k and k not in a.affs and not any(x in {y.id for y in ms.affiliations} for x in a.affs):
                            a.affs.append(k)
                    after_aff = not acm
            elif n.name in ("email", "ead") and cur:
                url = n.opt and n.opt[0].inner.strip() == "url"
                v = self.group_after(n).strip()
                self.use(n)
                if url:
                    cur.url = v
                else:
                    cur.emails += [e for e in (emails_in(v) or [v]) if e and e not in cur.emails]
            elif n.name in ("orcid", "orcidlink", "orcidID", "orcidicon") and cur:
                cur.orcid = _orcid(self.group_after(n) or n.src)
                self.use(n)
            elif n.name == "credit" and cur:
                cur.credit = oneline(self.group_after(n))
                self.use(n)
            elif n.name == "cormark" and cur:
                cur.corresponding = True
                self.use(n)
            elif n.name in ("fnmark", "authornotemark") and cur:
                fn_refs += [(cur, k) for k in split_keys(n.opt[0].inner if n.opt else "1")]
                self.use(n)
            elif n.name in ("cortext", "fntext", "nonumnote", "authornote", "corresp", "corrauth", "authormark", "presentaddress", "corr", "equalcont"):
                v = oneline(self.group_after(n))
                self.use(n)
                if n.name == "fntext":
                    fn_text[n.opt[0].inner.strip() if n.opt else "1"] = v
                elif n.name in ("cortext", "corresp", "corr", "corrauth"):
                    if es := emails_in(v):
                        self._leftover_emails(es, corresponding=True)
                elif n.name == "nonumnote":
                    self._note(v, [])
                elif n.name == "authornote" and cur:
                    cur.notes.append(v)
                elif n.name == "equalcont" and cur:
                    cur.notes.append(v)
        for a, k in fn_refs:
            if k in fn_text:
                a.notes.append(fn_text[k])
        ids = {x.id for x in ms.affiliations}
        for a in ms.authors:
            bad = [k for k in a.affs if k not in ids]
            a.affs = [k for k in a.affs if k in ids]
            if bad and ids:
                ms.unsure.append(f"Author {a.plain} refers to affiliation {', '.join(bad)}, which is not defined")

    def _cas_keys(self, a: Author | None, s: str) -> None:
        if a:
            for k, v in parse_kv(s):
                if k == "orcid":
                    a.orcid = _orcid(v)

    def _superscript(self, m: Macro, addresses: list[Macro]) -> None:
        self.use(m)
        for name, marks, extra in split_names(m.mand[0].children, m.arg()):
            a = Author(name, affs=[k for k in marks if k.isalnum()], notes=["*"] if "*" in marks else [])
            a.orcid = next((_orcid(x.src) for x in extra if "orcid" in x.name.lower()), "")
            self.ms.authors.append(a)
        for ad in addresses:
            self.use(ad)
            for mark, text in split_affils(ad.mand[-1].children):
                self._address(mark, text)
        if len(self.ms.affiliations) == 1:
            for a in self.ms.authors:
                a.affs = a.affs or [self.ms.affiliations[0].id]

    def _address(self, mark: str, text: str) -> None:
        es = emails_in(text)
        clean = _strip(re.sub(r"[;,.]?\s*(E-?mails?|Correspondence)\s*:.*$", "", _drop_emails(text), flags=re.I | re.S))
        if clean:
            self.aff(clean, key=mark)
        owners = [a for a in self.ms.authors if mark in a.affs] or self.ms.authors
        left = assign_emails(owners, es)
        if left:
            self._leftover_emails(left)

    def _leftover_emails(self, es: list[str], corresponding: bool = False) -> None:
        before = {id(a): len(a.emails) for a in self.ms.authors}
        left = assign_emails(self.ms.authors, [e for e in es if not any(e in a.emails for a in self.ms.authors)])
        if corresponding:
            hit = [a for a in self.ms.authors if len(a.emails) > before[id(a)] or any(e in a.emails for e in es)]
            for a in hit:
                a.corresponding = True
        cor = [a for a in self.ms.authors if a.corresponding]
        if left and len(cor) == 1:
            cor[0].emails += left
        elif left:
            self.ms.unsure.append(f"Could not tell which author owns {', '.join(left)}")

    def _clean_marks(self) -> None:
        for a in self.ms.authors:
            a.notes = [n for n in a.notes if n != "*"]

    def _ieee_blocks(self, m: Macro) -> None:
        self.use(m)
        ms = self.ms
        ns = m.mand[0].children
        cur: list[Author] = []
        for n in ns:
            if isinstance(n, Macro) and n.name == "IEEEauthorblockN" and n.mand:
                cur = []
                for name, marks, extra in split_names(n.mand[0].children, n.arg()):
                    a = Author(re.sub(r"^\d+(st|nd|rd|th)\s+", "", name), affs=marks)
                    a.name = re.sub(r"^\\textsuperscript\{\w+\}\s*", "", a.name)
                    cur.append(a)
                    for x in extra:
                        if x.name == "thanks":
                            self._note(x.arg(), [a])
                ms.authors += cur
            elif isinstance(n, Macro) and n.name == "IEEEauthorblockA" and n.mand:
                kids = n.mand[0].children
                if any(_marks_of(c) for c in kids):
                    for mark, text in split_affils(kids):
                        self._address(mark, text)
                    continue
                text = n.arg()
                lines = [_strip(x) for x in re.split(r"\\\\(?:\[[^\]]*\])?", text)]
                es = [e for ln in lines for e in emails_in(ln)]
                orc = [_orcid(ln) for ln in lines if _orcid(ln)]
                keep = [ln for ln in lines if ln and not emails_in(ln) and not _orcid(ln)]
                keep = [re.sub(r"\\(textit|emph)\{((?:[^{}]|\{[^{}]*\})*)\}", r"\2", ln) for ln in keep]
                if keep:
                    k = self.aff(", ".join(keep))
                    for a in cur:
                        a.affs = [k]
                for e in assign_emails(cur, es):
                    if cur:
                        cur[0].emails.append(e)
                for a, o in zip(cur, orc, strict=False):
                    a.orcid = o
            elif isinstance(n, Macro) and n.name == "thanks":
                self._note(n.arg(), [])
        ids = {x.id for x in ms.affiliations}
        for a in ms.authors:
            a.affs = [k for k in a.affs if k in ids]

    def _single(self, m: Macro) -> None:
        """One \\author with several names: IEEE journals, LNCS, article, Taylor & Francis."""
        self.use(m)
        ms = self.ms
        arg = m.mand[0]
        kids = arg.children
        inst = self.find("institute", "affiliation", "address", "affil")
        name_cmd = next((c for c in kids if isinstance(c, Macro) and c.name == "name"), None)
        if name_cmd is not None:  # interact.cls: \author{\name{...} \affil{...}}
            ng, _ = _args_after(kids, kids.index(name_cmd))
            names = ng[0].children if ng else []
            aff_macro = next((c for c in kids if isinstance(c, Macro) and c.name == "affil"), None)
            for name, marks, extra in split_names(names, ""):
                a = Author(name, affs=[k for k in marks if k != "*"], corresponding="*" in marks)
                for x in extra:
                    if x.name == "thanks":
                        a.corresponding = "CONTACT" in x.src or a.corresponding
                        a.emails += emails_in(x.src)
                ms.authors.append(a)
            if aff_macro and aff_macro.mand:
                for mark, text in split_affils(aff_macro.mand[-1].children):
                    self._address(mark, text)
            return
        # "Name \\ Address \\ email \and Name \\ ..." as in article.cls
        blocks: list[list[Node]] = [[]]
        for c in kids:
            if isinstance(c, Macro) and c.name in ("and", "And", "AND"):
                blocks.append([])
            else:
                blocks[-1].append(c)
        thanks: list[Macro] = []
        any_lines = any(isinstance(c, Macro) and c.name == "\\" for b in blocks for c in b)
        marked = any(_marks_of(c) for b in blocks for c in b)
        for b in blocks:
            cut = next((i for i, c in enumerate(b) if isinstance(c, Macro) and c.name == "\\"), len(b)) if any_lines and not (marked and len(blocks) == 1) else len(b)
            if any_lines and marked and len(blocks) == 1:
                self._marked_block(b, thanks)
                break
            cur = []
            for name, marks, extra in split_names(b[:cut], ""):
                a = Author(name, affs=[k for k in marks if k != "*"], corresponding="*" in marks)
                for x in extra:
                    if x.name == "thanks":
                        thanks.append(x)
                    elif x.name == "IEEEmembership":
                        a.membership = oneline(x.arg()).strip(" ,")
                    elif "orcid" in x.name.lower():
                        a.orcid = _orcid(x.src)
                    elif x.name == "email":
                        a.emails += emails_in(x.src)
                cur.append(a)
            ms.authors += cur
            if cut < len(b):
                tail = "".join(c.src for c in b[cut + 1 :] if not isinstance(c, Comment) and not (isinstance(c, Macro) and c.name == "thanks"))
                thanks += [c for c in b[cut + 1 :] if isinstance(c, Macro) and c.name == "thanks"]
                lines = [_strip(x) for x in re.split(r"\\\\(?:\[[^\]]*\])?", tail)]
                es = [e for ln in lines for e in emails_in(ln)]
                keep = [ln for ln in (_strip(_drop_emails(x)) for x in lines) if ln]
                if keep:
                    k = self.aff(", ".join(keep))
                    for a in cur:
                        a.affs = [k]
                for e in assign_emails(cur, es):
                    if cur:
                        cur[0].emails.append(e)
        for x in thanks:
            self._note(x.arg(), [])
        for m2 in inst:
            self.use(m2)
            for i, (mark, text) in enumerate(split_affils(m2.mand[-1].children), 1):
                key = mark or str(i)
                doc = parse(text)
                at = next((n for n in doc.children if isinstance(n, Macro) and n.name == "at"), None)
                if at:  # svjour3: \institute{A. Name \at Address \\ \email{..}}
                    names = _norm(text[: at.start])
                    text = text[at.end :]
                    for a in ms.authors:
                        if _norm(a.split()[1]) in names:
                            a.affs.append(key)
                self._address(key, text)
        ids = [x.id for x in ms.affiliations]
        for a in ms.authors:
            a.affs = [k for k in a.affs if k in ids] or (ids if len(ids) == 1 else [])

    def _marked_block(self, b: list[Node], thanks: list[Macro]) -> None:
        """\\author{A$^1$, B$^2$ \\\\ $^1$Dept A \\\\ $^2$Dept B \\\\ {a,b}@x.org}"""
        lines: list[list[Node]] = [[]]
        for c in b:
            if isinstance(c, Macro) and c.name == "\\":
                lines.append([])
            elif isinstance(c, Macro) and c.name == "thanks":
                thanks.append(c)
            else:
                lines[-1].append(c)
        in_names = True
        rest: list[tuple[str, str]] = []
        for ln in lines:
            first = next((c for c in ln if not (isinstance(c, Text) and not c.src.strip()) and not isinstance(c, Comment)), None)
            if first is None:
                continue
            if in_names and (_marks_of(first) is None) and any(_marks_of(c) for c in ln) or not self.ms.authors:
                for name, marks, extra in split_names(ln, ""):
                    a = Author(name, affs=[k for k in marks if k != "*"], corresponding="*" in marks)
                    a.orcid = next((_orcid(x.src) for x in extra if "orcid" in x.name.lower()), "")
                    self.ms.authors.append(a)
                continue
            in_names = False
            rest += split_affils(ln) or []
        for mark, text in rest:
            if mark or not emails_in(text):
                if not mark and self.ms.affiliations:
                    self.ms.affiliations[-1].text += ", " + _strip(text)
                else:
                    self._address(mark or "1", text)
            else:
                self._leftover_emails(emails_in(text))

    def _note(self, raw: str, owners: list[Author]) -> None:
        """An IEEE style \\thanks: affiliation, funding, dates or a remark."""
        ms = self.ms
        s = oneline(raw)
        # "\\emph{(Corresponding author: X.)}" can be part of any note
        cor = re.compile(r"(\\(?:emph|textit)\s*\{\s*|\{\s*\\(?:it|em)\s+)?\(?\s*\*?\s*Corresponding authors?\b\s*(?:is|are)?\s*[:.]?\s*((?:[^(){}.]|\{[^{}]*\}|(?<=\b[A-Z])\.)*)\.?\s*\)?\.?", re.I)
        if m := cor.search(s):
            names = _norm(m[2])
            hits = [a for a in ms.authors if _norm(a.split()[1]) and _norm(a.split()[1]) in names]
            for a in hits:
                a.corresponding = True
            if not hits and owners:
                owners[0].corresponding = True
            if hits or not names:
                tail = s[m.end() :]
                s = s[: m.start()] + (tail.replace("}", "", 1) if m[1] else tail)
                s = s.strip().strip(".").strip()
        sentences = re.split(r"(?<=[a-z\d)}])\.\s+(?=[A-Z\\])", s)
        keep: list[str] = []
        for x in sentences:
            x = x.strip().rstrip(".")
            if not x or x == "}":
                continue
            m = re.match(r"(.*?)\s+(?:is|are|was|were)\s+(?:also\s+)?with\s+(.*)$", x, re.S)
            if m:
                self._are_with(m[1], m[2], owners)
            elif re.match(r"(Manuscript|This (article|paper|manuscript|work) was)?\s*(received|submitted|revised|accepted|recommended)", x, re.I) or re.match(r"Manuscript\b|Date of (publication|current)", x, re.I):
                self.drop("Submission dates", x, "belongs to the previous journal")
            elif re.search(r"\b(support|fund|grant|sponsor|financ)", x, re.I):
                ms.funding.append(x + ".")
            elif re.match(r"\(?e-?mails?\b", x, re.I):
                self._leftover_emails(emails_in(x))
            elif re.match(r"(Digital Object Identifier|Color versions|IEEE )", x):
                self.drop("Journal note", x, "belongs to the previous journal")
            else:
                keep.append(x + ".")
        if keep:
            text = " ".join(keep)
            if owners:
                owners[0].notes.append(text)
            else:
                ms.title_notes.append(text)

    def _are_with(self, who: str, where: str, owners: list[Author]) -> None:
        ms = self.ms
        es = emails_in(where)
        place = re.sub(r"\(?\s*e-?mails?\s*:.*$", "", where, flags=re.I | re.S)
        place = re.sub(r",?\s+and also with\s+", "; ", place)
        place = _strip(re.sub(r"^the\s+", "", place.strip())).rstrip(" .(")
        w = _norm(who)
        if re.search(r"\b(authors|all)\b", who, re.I) and "author" in who.lower():
            mine = ms.authors
        else:
            mine = [a for a in ms.authors if _norm(a.split()[1]) and _norm(a.split()[1]) in w]
        mine = mine or owners
        if not mine:
            ms.unsure.append(f"Could not match this affiliation to an author: {oneline(who)} / {place}")
        if place:
            k = self.aff(place)
            for a in mine:
                if k not in a.affs:
                    a.affs.append(k)
        left = assign_emails(mine or ms.authors, es)
        if left:
            self._leftover_emails(left)

    # -- abstract, keywords, highlights -------------------------------------
    def _abstract(self) -> None:
        for n in self.top:
            if isinstance(n, Env) and n.name in ("abstract", "onecolabstract"):
                self.use(n)
                body = n.body.strip()
                # keywords inside the abstract (LNCS, article)
                sub = [c for c in n.children if isinstance(c, Macro) and c.name in ("keywords", "keyword") and c.mand]
                if sub:
                    self.ms.keywords = _split_kw(sub[0].arg())
                    body = (self.t[n.body_start : sub[0].start] + self.t[sub[0].end : n.body_end]).strip()
                self.ms.abstract = body
                return
            if isinstance(n, Macro) and n.name in ("abstract", "abstracttext") and n.mand:
                self.use(n)
                self.ms.abstract = n.arg().strip()
                return

    def _keywords(self) -> None:
        for n in self.top:
            if isinstance(n, Env) and n.name in ("IEEEkeywords", "keyword", "keywords", "KeyWords"):
                self.use(n)
                self.ms.keywords = _split_kw(n.body)
            elif isinstance(n, Macro) and n.name in ("keywords", "keyword", "Keywords", "KEYWORDS"):
                v = self.group_after(n)
                self.use(n)
                if v:
                    self.ms.keywords = _split_kw(v)
        if not self.ms.keywords:
            # "\textbf{Keywords:} a, b" as a paragraph of its own
            for i, n in enumerate(self.top):
                if isinstance(n, Macro) and n.name in ("textbf", "textit", "emph", "noindent", "paragraph") and re.match(r"\s*(key\s?words|index terms)", to_plain(n.children), re.I):
                    tail = []
                    for c in self.top[i + 1 :]:
                        if isinstance(c, (Par, Env)) or isinstance(c, Macro) and c.name in specs.SECTIONS:
                            break
                        tail.append(c)
                    kw = _split_kw(re.sub(r"^[\s:.\-–—]+", "", "".join(c.src for c in tail)))
                    if kw:
                        self.ms.keywords = kw
                        for c in [n, *tail]:
                            self.use(c)
                    break

    def _extras(self) -> None:
        ms = self.ms
        for n in self.top:
            if isinstance(n, Env) and n.name == "highlights":
                self.use(n)
                ms.highlights = split_items(n)
            elif isinstance(n, Env) and n.name == "graphicalabstract":
                self.use(n)
                ms.graphical_abstract = n.body.strip()
            elif isinstance(n, Env) and n.name in ("CCSXML",):
                self.use(n)
                self.drop("ACM classification", n.body, "only used by ACM journals")
            elif isinstance(n, Macro) and n.name in FRONT_DROP and id(n) not in self.used:
                gs, _ = _args_after(self.top, self.top.index(n)) if not n.mand else ([], 0)
                takes = n.name in ("journal", "jyear", "received", "revised", "accepted", "ccsdesc", "copyrightyear", "setcopyright", "pubyear", "IEEEpubid", "date") or n.name.startswith("acm")
                val = n.arg() if n.mand else (gs[0].inner if gs and takes else "")
                if takes:
                    for g in gs:
                        self.use(g)
                self.use(n)
                if FRONT_DROP[n.name] and val.strip():
                    self.drop(FRONT_DROP[n.name].capitalize(), val, "belongs to the previous journal")

    # -- bibliography, biographies -------------------------------------------
    def _bibliography(self) -> None:
        ms = self.ms
        for n in self.doc.live():
            if isinstance(n, Macro):
                if n.name == "bibliography" and n.mand:
                    ms.bib_files += [k for k in split_keys(n.arg())]
                    self.use(n)
                elif n.name == "bibliographystyle" and n.mand:
                    ms.bib_style = n.arg().strip()
                    self.use(n)
                elif n.name == "addbibresource" and n.mand:
                    ms.bib_files.append(re.sub(r"\.bib$", "", n.arg().strip()))
                    self.use(n)
                elif n.name == "printbibliography":
                    self.use(n)
                    ns = n.parent.children if n.parent else self.doc.children
                    i = ns.index(n)
                    if i + 1 < len(ns) and isinstance(ns[i + 1], Text) and ns[i + 1].src.lstrip().startswith("["):
                        self.use(ns[i + 1])
            elif isinstance(n, Env) and n.name == "thebibliography":
                ms.bib_inline = n.src
                self.use(n)

    def _bios(self) -> None:
        ns = self.top
        for i, n in enumerate(ns):
            if isinstance(n, Env) and n.name in ("IEEEbiography", "IEEEbiographynophoto", "biography"):
                self.use(n)
                photo = n.opt[0].inner if n.opt else ""
                name = n.mand[0].inner if n.mand else ""
                self.ms.bios.append(Bio(oneline(name), n.body.strip(), photo.strip()))
            elif isinstance(n, Macro) and n.name == "bio":  # cas: \bio{photo} text \endbio
                self.use(n)
                buf = []
                for c in ns[i + 1 :]:
                    self.use(c)
                    if isinstance(c, Macro) and c.name == "endbio":
                        break
                    buf.append(c.src)
                self.ms.bios.append(Bio("", "".join(buf).strip(), n.arg().strip()))

    # -- preamble -----------------------------------------------------------
    def _preamble(self) -> None:
        ms = self.ms
        nodes = _resolve_ieee_conditionals([n for n in self.doc.children if not (isinstance(n, Env) and n.name == "document")], ms)
        end = self.doc.document.start if self.doc.document else len(self.t)
        nodes = [n for n in nodes if n.start < end]
        i = 0
        while i < len(nodes):
            n = nodes[i]
            i += 1
            if id(n) in self.used:
                continue
            if isinstance(n, (Text, Par)):
                if n.src.strip():
                    ms.preamble.append(("other", n.src))
                else:
                    ms.preamble.append(("space", n.src))
                continue
            if isinstance(n, Comment):
                if n.src.startswith(("% Converted by LaTeX Journal Editor", "% Converted by Galley Studio", "% The original manuscript was not changed. See conversion-report", "% Points that need your attention are listed")):
                    continue  # written by an earlier conversion
                ms.preamble.append(("comment", n.src))
                continue
            if isinstance(n, Macro):
                if n.name in ("usepackage", "RequirePackage") and n.mand:
                    before = [o for o in n.opt if o.start < n.mand[0].start]
                    opts = oneline(before[0].inner) if before else ""
                    for k in split_keys(n.arg()):
                        ms.packages.append((k, opts, n.src))
                        ms.preamble.append(("package", k))
                        if k == "biblatex":
                            ms.biblatex, ms.biblatex_options = True, opts
                    continue
                name = n.name
                if name in LAYOUT_CMDS:
                    # \setlength\foo{..} on the author's own lengths stays
                    own = name in ("setlength", "addtolength") and not re.search(
                        r"\\(textwidth|textheight|oddsidemargin|evensidemargin|topmargin|headheight|headsep|columnsep|parindent|parskip|paperwidth|paperheight|footskip|hoffset|voffset|topskip|marginparwidth|abovecaptionskip|belowcaptionskip|textfloatsep|floatsep|intextsep|dbltextfloatsep)", n.src)
                    src, j = self._with_args(nodes, i - 1)
                    i = j
                    ms.preamble.append(("definition" if own else "layout", src))
                    continue
                if name in ("newcommand", "renewcommand", "def", "gdef", "edef", "xdef", "let", "DeclareMathOperator", "newtheorem", "spnewtheorem", "theoremstyle",
                            "newenvironment", "renewenvironment", "providecommand", "DeclareRobustCommand", "NewDocumentCommand", "RenewDocumentCommand",
                            "DeclareDocumentCommand", "ProvideDocumentCommand", "NewDocumentEnvironment"):
                    if name == "let":
                        j = i
                        while j < len(nodes) and j < i + 4 and not nodes[j].src.endswith("\n") and not (isinstance(nodes[j], Text) and "\n" in nodes[j].src):
                            j += 1
                        ms.preamble.append(("definition", self.t[n.start : nodes[j - 1].end]))
                        i = j
                        continue
                    ms.preamble.append(("definition", n.src))
                    continue
                src, j = self._with_args(nodes, i - 1)
                i = j
                ms.preamble.append(("setup", src))
                continue
            ms.preamble.append(("other", n.src))

    def _with_args(self, nodes: list[Node], i: int) -> tuple[str, int]:
        """Source of a command including [..] and {..} that follow it on the same line."""
        n = nodes[i]
        end, j = n.end, i + 1
        while j < len(nodes):
            c = nodes[j]
            if isinstance(c, Group) and not isinstance(c, Arg):
                end = c.end
                j += 1
            elif isinstance(c, Text) and re.fullmatch(r"\s*(\[[^\]]*\]|=\S*)?\s*", c.src) and "\n" not in c.src.rstrip("\n") and c.src.strip():
                end = c.end
                j += 1
            else:
                break
        return self.t[n.start : end], j

    # -- body ---------------------------------------------------------------
    def _body(self) -> None:
        """Split the rest into body, appendix and back matter, verbatim."""
        ms = self.ms
        dn = self.doc.document
        if not dn:
            return
        ns = [n for n in self.top if n.start >= dn.body_start]
        dest = "body"
        buf: dict[str, list[str]] = {"body": [], "appendix": []}
        cur: BackSection | None = None
        chunks: list[str] = []

        def flush() -> None:
            nonlocal cur, chunks
            if cur is not None:
                cur.text = "".join(chunks).strip()
                ms.back.append(cur)
            cur, chunks = None, []

        i = 0
        while i < len(ns):
            n = ns[i]
            i += 1
            if id(n) in self.used:
                continue
            if isinstance(n, Macro):
                if n.name in ("appendix", "appendices"):
                    flush()
                    dest = "appendix"
                    if n.name == "appendix" and i < len(ns) and isinstance(ns[i], Text) and (m := re.match(r"\s*\[([^\]]*)\]", ns[i].src)):
                        # IEEEtran: \appendix[Title]
                        buf["appendix"].append(f"\\section{{{m[1]}}}" + ns[i].src[m.end() :])
                        i += 1
                    continue
                kind, title, consumed = "", "", []
                if n.name in ("section", "subsection", "subsubsection", "paragraph", "chapter") and n.mand:
                    title = n.mand[-1].inner
                    kind = back_kind(title)
                    if kind and not n.star and dest == "appendix":
                        kind = ""  # a numbered appendix section stays where it is
                elif n.name in ("bmhead", "ack", "acknowledgments", "acknowledgements", "acknowledgment", "acknowledgement", "funding", "authorcontributions",
                                "conflictsofinterest", "dataavailability", "supplementary", "institutionalreview", "informedconsent", "conflict", "Ack", "competing"):
                    gs, _ = _args_after(ns, i - 1)
                    val = n.arg() if n.mand else (gs[0].inner if gs else "")
                    if n.name == "bmhead":
                        title, kind = val, back_kind(val) or "other"
                        consumed = gs
                    else:
                        flush()
                        k = {"funding": "funding", "authorcontributions": "credit", "conflictsofinterest": "conflict", "conflict": "conflict", "competing": "conflict",
                             "dataavailability": "data", "supplementary": "supplementary", "institutionalreview": "ethics", "informedconsent": "ethics"}.get(n.name, "acknowledgments")
                        for g in gs:
                            self.use(g)
                        if val.strip():
                            ms.back.append(BackSection(k, TITLES[k], val.strip()))
                        else:
                            cur = BackSection(k, TITLES[k], "")
                        continue
                if kind:
                    flush()
                    for g in consumed:
                        self.use(g)
                    cur = BackSection(kind, title.strip().rstrip("."), "")
                    # the label of the heading goes with it
                    continue
                if n.name in specs.SECTIONS and specs.SECTIONS[n.name] <= 2:
                    flush()
            elif isinstance(n, Env) and n.name in ("acks", "acknowledgements", "acknowledgments", "acknowledgement", "acknowledgment", "ack", "credits"):
                flush()
                ms.back.append(BackSection("acknowledgments", TITLES["acknowledgments"], n.body.strip()))
                continue
            elif isinstance(n, Env) and n.name in ("appendices", "appendix", "subappendices"):
                flush()
                skip = {id(a) for a in n.args}
                buf["appendix"] += [c.src for c in n.children if id(c) not in skip and id(c) not in self.used]
                continue
            (chunks if cur is not None else buf[dest]).append(n.src)
        flush()
        ms.body = _tidy("".join(buf["body"]))
        ms.appendix = _tidy("".join(buf["appendix"]))

    def _finish(self) -> None:
        ms = self.ms
        if not ms.title:
            ms.unsure.append("No title was found")
        if not ms.authors:
            ms.unsure.append("No authors were found")
        for a in ms.authors:
            if ms.affiliations and not a.affs:
                ms.unsure.append(f"No affiliation was found for {a.plain}")
        ms.funding = list(dict.fromkeys(ms.funding))


TITLES = {
    "acknowledgments": "Acknowledgments", "credit": "CRediT authorship contribution statement", "conflict": "Declaration of competing interest",
    "data": "Data availability", "code": "Code availability", "funding": "Funding", "ethics": "Ethics statement", "supplementary": "Supplementary material",
    "abbreviations": "Abbreviations", "ai": "Declaration of generative AI use", "other": "",
}


def _drop_emails(s: str) -> str:
    s = re.sub(r"\\(email|texttt|url|ead|mailto)\{[^{}]*@[^{}]*\}", "", s)
    s = re.sub(r"\\texttt\{\\?\{[^{}]*\\?\}@[^{}]*\}", "", s)
    return _EMAIL.sub("", _EMAIL_GROUP.sub("", s))


def _split_kw(s: str) -> list[str]:
    s = re.sub(r"(?<!\\)%[^\n]*(\n|$)", " ", s)
    parts = re.split(r"\\sep\b|\\and\b|\\\\|\\cdot\b|\$\\cdot\$|\\KWD\b", s)
    if len(parts) == 1:
        parts = split_top(s, ";") if ";" in s else split_top(s, ",")
    out = [oneline(p).strip(" .,;") for p in parts]
    return [p for p in out if p]


def split_top(s: str, sep: str) -> list[str]:
    """Split at separators that are not inside braces or math."""
    out, d, math, cur = [], 0, False, []
    prev = ""
    for c in s:
        if prev != "\\":
            if c == "{":
                d += 1
            elif c == "}":
                d -= 1
            elif c == "$":
                math = not math
        if c == sep and d == 0 and not math:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        prev = c
    out.append("".join(cur))
    return out


def parse_kv(s: str) -> list[tuple[str, str]]:
    s = re.sub(r"(?<!\\)%[^\n]*(\n|$)", " ", s)
    out = []
    for part in split_top(s, ","):
        if "=" in part:
            k, v = part.split("=", 1)
            v = v.strip()
            if v.startswith("{") and v.endswith("}"):
                v = v[1:-1]
            out.append((k.strip(), v.strip()))
    return out


def split_items(env: Env) -> list[str]:
    out, cur = [], None
    skip = {id(a) for a in env.args}
    for c in env.children:
        if id(c) in skip:
            continue
        if isinstance(c, Macro) and c.name == "item":
            if cur is not None:
                out.append("".join(cur).strip())
            cur = []
        elif cur is not None:
            cur.append(c.src)
    if cur is not None:
        out.append("".join(cur).strip())
    return [x for x in out if x]


def _tidy(s: str) -> str:
    s = re.sub(r"\n[ \t]*\n([ \t]*\n)+", "\n\n", s)
    return s.strip("\n") + "\n" if s.strip() else ""


def columns(cls: str, options: list[str]) -> int:
    o = set(options)
    if o & {"twocolumn", "reprint", "5p", "sn-twocol", "sigconf", "sigplan", "conference"} or cls in ("cas-dc",):
        return 2
    if o & {"onecolumn", "1p", "3p", "preprint", "review", "manuscript", "draftcls", "peerreviewca", "draftclsnofoot"}:
        return 1
    if cls in ("IEEEtran", "ieeeaccess", "IEEEconf", "ieeeconf"):
        return 2
    return 1


def _resolve_ieee_conditionals(nodes: list[Node], ms: Manuscript) -> list[Node]:
    """IEEE templates wrap packages in \\ifCLASSOPTIONcompsoc ... \\else ... \\fi. Keep the branch that applies."""
    truth = {"ifCLASSOPTIONcompsoc": "compsoc" in ms.cls_options, "ifCLASSINFOpdf": True, "ifCLASSOPTIONcaptionsoff": "captionsoff" in ms.cls_options,
             "ifCLASSOPTIONonecolumn": "onecolumn" in ms.cls_options, "ifCLASSOPTIONtwocolumn": "onecolumn" not in ms.cls_options}
    out: list[Node] = []
    stack: list[bool] = []
    known: list[bool] = []
    for n in nodes:
        if isinstance(n, Macro):
            if n.name in truth:
                stack.append(truth[n.name])
                known.append(True)
                continue
            if n.name.startswith("if") and len(n.name) > 2 and n.name not in ("ifthenelse",):
                known.append(False)
            elif n.name == "else" and known and known[-1]:
                stack[-1] = not stack[-1]
                continue
            elif n.name == "fi" and known:
                if known.pop():
                    stack.pop()
                    continue
        if all(stack):
            out.append(n)
    return out


def read(proj: Project) -> Manuscript:
    return Reader(proj).read()
