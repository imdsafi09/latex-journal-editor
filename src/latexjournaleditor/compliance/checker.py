"""Checks a manuscript before submission.

Every finding says where its rule comes from:
  template   read from the official template or class of this project
  guideline  published general guidance of the publisher (a journal can differ)
  general    good practice, not a rule of the journal
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..biblio import refs
from ..biblio.bibtex import parse_bib
from ..build.engine import BuildResult
from ..convert.manuscript import Manuscript, back_kind, read
from ..convert.template import TemplateProfile, analyse
from ..core.diagnostics import Diagnostic, Severity
from ..figures import images
from ..latex import specs
from ..latex.parser import Env, Macro, parse, to_plain
from ..latex.structure import words
from ..project.model import Project
from ..templates.catalog import Rule, rules_for
from ..texenv import packages as pk

E, W, I = Severity.ERROR, Severity.WARNING, Severity.INFO
SOURCES = {"template": "Official template", "guideline": "Publisher guideline", "general": "General recommendation"}


@dataclass
class Limits:
    """Limits of the target journal that the user typed in."""

    max_pages: int = 0
    max_words: int = 0
    max_abstract: int = 0


@dataclass
class Compliance:
    findings: list[Diagnostic] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    cls: str = ""

    def count(self, s: Severity) -> int:
        return sum(d.severity == s for d in self.findings)


class Checker:
    def __init__(self, proj: Project, find: Callable[[str], Path | None] = lambda n: None, build: BuildResult | None = None, profile: TemplateProfile | None = None, limits: Limits | None = None):
        self.p, self.find, self.build, self.lim = proj, find, build, limits or Limits()
        self.r = Compliance()
        self.profile = profile
        self.ms = read(proj)
        self.r.cls = self.ms.cls
        self.rules = rules_for(self.ms.cls)

    def add(self, sev: Severity, msg: str, area: str, src: str = "general", file: Path | str = "", line: int = 0, hint: str = "", url: str = "", code: str = "") -> None:
        self.r.findings.append(Diagnostic(sev, msg, str(file), line, code or area.lower().replace(" ", "-"), "compliance", hint, {"area": area, "origin": src, "url": url}))

    def run(self) -> Compliance:
        p = self.p
        if not p.main:
            self.add(E, "The project has no main .tex file", "Structure")
            return self.r
        self._structure()
        self._references()
        self._floats()
        self._images()
        self._packages()
        self._bibliography()
        self._declarations()
        self._layout()
        self._counts()
        self._files()
        self.r.findings.sort(key=lambda d: (d.severity.rank, d.data["area"]))
        return self.r

    def rule(self, key: str) -> Rule | None:
        return next((r for r in self.rules if r.key == key), None)

    def _docs(self):
        for f in self.p.tex_files():
            yield f, *self.p.parsed(f)

    # -- parts ------------------------------------------------------------
    def _structure(self) -> None:
        ms: Manuscript = self.ms
        main = self.p.main
        if not ms.title:
            self.add(E, "The manuscript has no title", "Structure", "template", main)
        if not ms.authors:
            self.add(E, "No authors were found", "Authors", "template", main, hint="Anonymous submissions may leave them out on purpose.")
        for a in ms.authors:
            if not a.affs:
                self.add(W, f"{a.plain} has no affiliation", "Authors", "template", main)
        if ms.authors and not any(a.corresponding for a in ms.authors):
            self.add(W, "No corresponding author is marked", "Authors", "general", main)
        for x in ms.unsure:
            if "affiliation" not in x:
                self.add(W, x, "Authors", "general", main)
        sec = self.rule("sections")
        src, url = ("guideline", sec.url) if sec else ("general", "")
        if not ms.abstract:
            self.add(E if sec else W, "The abstract is missing", "Structure", src, main, url=url)
        if not ms.keywords:
            self.add(W if sec else I, "Keywords are missing", "Structure", src, main, url=url)
        if (k := self.rule("keywords")) and ms.keywords and not k.value[0] <= len(ms.keywords) <= k.value[1]:
            self.add(W, f"{len(ms.keywords)} keywords. {k.text}", "Structure", "guideline", main, url=k.url)
        if h := self.rule("highlights"):
            lo, hi, chars = h.value
            if not ms.highlights:
                self.add(I, "No highlights. " + h.text, "Structure", "guideline", main, url=h.url)
            elif not lo <= len(ms.highlights) <= hi:
                self.add(W, f"{len(ms.highlights)} highlights. {h.text}", "Structure", "guideline", main, url=h.url)
            for x in ms.highlights:
                n = len(" ".join(to_plain(x).split()))
                if n > chars:
                    self.add(W, f"A highlight has {n} characters (limit {chars}): {to_plain(x)[:60]}...", "Structure", "guideline", main, url=h.url)
        for f, d, _ in self._docs():
            for i in d.issues:
                self.add(E if i.severity == "error" else W, i.message, "Syntax", "general", f, d.line_of(i.pos))
        prev = None
        base = 2
        for f, d, _ in self._docs():
            for m in d.macros(*specs.SECTIONS):
                if m.star or not m.mand:
                    continue
                lv = specs.SECTIONS[m.name]
                if prev is not None and lv > prev + 1:
                    self.add(W, f"\\{m.name} follows a heading {lv - prev} levels higher: {to_plain(m.arg())}", "Structure", "general", f, d.line_of(m.start), "Do not skip heading levels.")
                elif prev is None and lv > base and lv > 2:
                    self.add(W, f"The first heading is a \\{m.name}", "Structure", "general", f, d.line_of(m.start))
                prev = lv

    def _references(self) -> None:
        labels: dict[str, tuple] = {}
        refs_: set[str] = set()
        for f, d, fa in self._docs():
            for k, pos in fa.labels.items():
                for q in pos:
                    if k in labels:
                        self.add(E, f"Label {k} is defined twice", "References", "general", f, d.line_of(q))
                    labels.setdefault(k, (f, d.line_of(q)))
            refs_ |= {k for k, _ in fa.refs}
        for f, d, fa in self._docs():
            for k, pos in fa.refs:
                if k not in labels and "#" not in k and "\\" not in k:
                    self.add(E, f"Reference to an unknown label: {k}", "References", "general", f, d.line_of(pos), code="undefined-ref")
        self.labels, self.refs = labels, refs_

    def _floats(self) -> None:
        above = self.rule("table_caption")
        for f, d, _ in self._docs():
            for e in d.envs("figure", "figure*", "table", "table*"):
                what = e.name.rstrip("*")
                line = d.line_of(e.start)
                caps = [m for m in e.walk() if isinstance(m, Macro) and m.name in ("caption", "captionof", "tbl") and not any(isinstance(a, Env) and a.name in ("subfigure", "subtable", "minipage") and a is not e for a in _between(m, e))]
                labs = [m for m in e.walk() if isinstance(m, Macro) and m.name == "label"]
                if not caps:
                    self.add(W, f"This {what} has no caption", "Figures and tables", "general", f, line)
                elif not to_plain(caps[0].mand[-1].children).strip() if caps[0].mand else True:
                    self.add(W, f"This {what} has an empty caption", "Figures and tables", "general", f, line)
                if caps and labs and all(x.start < caps[0].start for x in labs) and what in ("figure", "table"):
                    self.add(E, f"The \\label of this {what} comes before \\caption, so references show the wrong number", "Figures and tables", "general", f, d.line_of(labs[0].start), "Move \\label after \\caption.", code="label-before-caption")
                if not labs:
                    self.add(I, f"This {what} has no label and cannot be referenced", "Figures and tables", "general", f, line)
                elif not any(x.arg().strip() in self.refs for x in labs):
                    self.add(W, f"The {what} {labs[0].arg()} is never mentioned in the text", "Figures and tables", "general", f, line)
                if what == "table" and caps and above:
                    tab = next((x for x in e.walk() if isinstance(x, Env) and x.name.startswith("tabular")), None)
                    if tab and caps[0].start > tab.start:
                        self.add(W, "The table caption is below the table. " + above.text, "Figures and tables", "guideline", f, d.line_of(caps[0].start), url=above.url)

    def _images(self) -> None:
        dpi, fmts = self.rule("dpi"), self.rule("image_formats")
        done = set()
        for dep in self.p.deps():
            if dep.kind != "image":
                continue
            d = self.p.parsed(dep.file)[0]
            line = d.line_of(dep.pos)
            if not dep.path:
                self.add(E, f"Image not found: {dep.ref}", "Figures and tables", "general", dep.file, line, code="missing-image")
                continue
            i = images.info(dep.path)
            if i.error:
                self.add(E, f"{dep.path.name} cannot be read ({i.error})", "Figures and tables", "general", dep.file, line)
                continue
            if fmts and dep.path.suffix.lower().lstrip(".") not in fmts.value and dep.path not in done:
                self.add(W, f"{dep.path.name}: {fmts.text}", "Figures and tables", "guideline", dep.file, line, url=fmts.url)
            done.add(dep.path)
            if i.kind == "raster":
                n = d.node_at(dep.pos + 1)
                m = n if isinstance(n, Macro) else next((a for a in n.ancestors() if isinstance(a, Macro) and a.name == "includegraphics"), None) if n else None
                opts = m.opt[0].inner if m and m.opt else ""
                star = any(isinstance(a, Env) and a.name.endswith("*") for a in (m.ancestors() if m else []))
                sub = next((a for a in (m.ancestors() if m else []) if isinstance(a, Env) and a.name in ("subfigure", "minipage")), None)
                w = images.printed_width(opts, self.ms.cls, star)
                if sub and w and sub.mand:
                    w = images.printed_width("width=" + sub.mand[0].inner, self.ms.cls, star) * (w / (images.WIDTHS.get(self.ms.cls, (w, w))[0] or w))
                if w:
                    got = images.effective_dpi(i, w)
                    limit = dpi.value if dpi else 300
                    if got < limit * 0.98:
                        self.add(W, f"{dep.path.name} prints at {got:.0f} dpi" + (f". {dpi.text}" if dpi else ", less than the usual 300 dpi"), "Figures and tables", "guideline" if dpi else "general", dep.file, line,
                                 f"It has {i.width:.0f} pixels for {w / 72:.1f} inches. Use a larger or a vector image.", dpi.url if dpi else "", code="low-resolution")
        for u in self.p.unused_images():
            self.add(I, f"Image is not used: {self.p.rel(u)}", "Files", "general", u)

    def _packages(self) -> None:
        for f, d, _ in self._docs():
            for x in pk.check(d, str(f)):
                self.add(x.severity, x.message, "Packages", "general", f, x.line, x.hint, code=x.code)
            for n, _, pos in self.p.parsed(f)[1].packages:
                if "\\" not in n and "#" not in n and not self.p._candidate(n + ".sty", f.parent) and self.find("article.cls") and not self.find(n + ".sty"):
                    self.add(E, f"Package {n} is not installed", "Packages", "general", f, d.line_of(pos), code="missing-package")

    def _bibliography(self) -> None:
        p = self.p
        entries, keys = {}, set()
        for b in p.bib_files():
            bf = parse_bib(p.text(b))
            for x in refs.validate(bf, str(b)):
                self.add(x.severity, x.message, "Bibliography", "general", b, x.line, x.hint, code=x.code)
            entries |= {e.key: (b, bf.text.count("\n", 0, e.start) + 1) for e in bf.entries}
        items = {k for _, _, fa in self._docs() for k in fa.bibitems}
        cited: set[str] = set()
        star = False
        for f, d, fa in self._docs():
            star = star or any(m.arg().strip() == "*" for m in d.macros("nocite"))
            for k, pos in fa.cites:
                cited.add(k)
                if k not in entries and k not in items and "#" not in k and k not in keys:
                    keys.add(k)
                    self.add(E, f"Citation without a bibliography entry: {k}", "Bibliography", "general", f, d.line_of(pos), code="undefined-citation")
        if not star:
            for k, (b, line) in entries.items():
                if k not in cited:
                    self.add(I, f"Entry {k} is never cited", "Bibliography", "general", b, line, code="unused-entry")
        self.r.stats["references"] = len(cited)
        ms, pr = self.ms, self._profile()
        if pr and pr.bib_style and ms.bib_style and not ms.biblatex:
            ok = {pr.bib_style, pr.bib_style + "N", pr.bib_style.replace("-names", ""), *(x.stem for x in pr.support if x.suffix == ".bst")}
            fam = {"IEEEtran": {"IEEEtranN", "IEEEtranS", "IEEEtranSN"}, "elsarticle-num": {"elsarticle-harv", "elsarticle-num-names"}, "elsarticle-harv": {"elsarticle-num", "elsarticle-num-names"}}
            if ms.bib_style not in ok | fam.get(pr.bib_style, set()):
                self.add(W, f"The bibliography style is {ms.bib_style}. The template uses {pr.bib_style}.", "Bibliography", "template", p.main)

    def _profile(self) -> TemplateProfile | None:
        """What the class of this project expects, read from the class itself."""
        if self.profile is None and self.ms.cls:
            try:
                cls = self.p._candidate(self.ms.cls + ".cls", self.p.main.parent) or self.find(self.ms.cls + ".cls")
                if cls:
                    from ..convert.template import _bib, _from_class_only, guess_columns, read_class

                    pr = TemplateProfile(self.p.root, self.ms.cls, self.ms.cls_options)
                    pr.info = read_class(cls, self.ms.cls, self.find)
                    pr.columns = guess_columns(pr, None)
                    from ..convert.template import _dialect

                    _dialect(pr, self.ms.doc, lambda *a, **k: None, lambda *a: "")
                    _from_class_only(pr)
                    _bib(pr, None, lambda *a, **k: None, lambda *a: "", self.find)
                    self.profile = pr
            except (OSError, ValueError):
                pass
        return self.profile

    def _declarations(self) -> None:
        ms = self.ms
        have = {b.kind for b in ms.back}
        # Declarations can also be sections of input files or paragraphs in one "Declarations" section.
        for _, d, _ in self._docs():
            have |= {k for m in d.macros("section", "subsection", "subsubsection", "paragraph", "bmhead", "textbf") if (k := back_kind(m.arg()))}
        have |= {"credit"} if any(a.credit for a in ms.authors) else set()
        have |= {"funding"} if ms.funding else set()
        ack = next((b.text for b in ms.back if b.kind == "acknowledgments"), "")
        if re.search(r"\b(fund|grant|support)", ack, re.I):
            have.add("funding")
        names = {"conflict": "declaration of competing interest", "credit": "author contribution statement", "data": "data availability statement", "funding": "funding statement", "ethics": "ethics statement"}
        asked = set()
        if self.profile:
            for k, t in self.profile.declarations:
                asked.add(k)
                if k not in have:
                    self.add(W, f"The template shows \"{t}\", which is missing", "Declarations", "template", self.p.main)
        for r in self.rules:
            if r.key == "declarations":
                for k in r.value:
                    if k not in have and k not in asked:
                        self.add(W, f"The {names.get(k, k)} is missing. {r.text}.", "Declarations", "guideline", self.p.main, url=r.url)
                        asked.add(k)
        if "funding" not in have and "funding" not in asked:
            self.add(I, "No funding or acknowledgment information was found", "Declarations", "general", self.p.main)

    def _layout(self) -> None:
        b = self.build
        pr = self._profile()
        for name, _, _ in self.ms.packages:
            if name in ("geometry", "a4wide", "fullpage", "titlesec") and pr and pr.cls not in ("article", "report"):
                self.add(W, f"Package {name} changes the page layout of the journal class", "Layout", "template", self.p.main)
        for m in self.ms.doc.macros("setlength", "addtolength", "linespread"):
            if re.search(r"\\(textwidth|textheight|oddsidemargin|evensidemargin|topmargin|columnsep|baselinestretch)|linespread", m.src) and pr and pr.cls not in ("article", "report"):
                self.add(W, f"This changes the page layout of the journal class: {m.src[:60]}", "Layout", "template", self.p.main)
        if not b:
            self.add(I, "Build the project to check boxes, page count and undefined references", "Layout")
            return
        for d in b.diagnostics:
            if d.code == "overfull" and d.data.get("points", 0) > 1:
                self.add(W if d.data["points"] > 5 else I, f"Text or a figure sticks out by {d.data['points']:.1f} pt", "Layout", "general", d.file, d.line, code="overfull")
            elif d.severity == E:
                self.add(E, d.message, "Build", "general", d.file, d.line, d.hint)
        n = sum(d.code == "underfull" for d in b.diagnostics)
        if n:
            self.add(I, f"{n} loosely spaced lines or pages (underfull boxes)", "Layout")

    def _counts(self) -> None:
        ms, st = self.ms, self.r.stats
        total = 0
        for i, (_, d, _) in enumerate(self._docs()):
            root = d.document if i == 0 else None
            total += len(words(d, (root.body_start, root.body_end) if root else None))
        st["words"] = total
        st["abstract words"] = len(words(parse(ms.abstract)))
        st["figures"] = sum(1 for _, d, _ in self._docs() for _ in d.envs("figure", "figure*"))
        st["tables"] = sum(1 for _, d, _ in self._docs() for _ in d.envs("table", "table*"))
        st["pages"] = self.build.pages if self.build else 0
        a = st["abstract words"]
        lim = self.profile.fact("Abstract length") if self.profile else ""
        if self.lim.max_abstract and a > self.lim.max_abstract:
            self.add(E, f"The abstract has {a} words. The limit is {self.lim.max_abstract}.", "Length", "guideline", self.p.main)
        elif lim.isdigit() and a > int(lim):
            self.add(W, f"The abstract has {a} words. The template names {lim}.", "Length", "template", self.p.main)
        elif (r := self.rule("abstract_words")) and a and not r.value[0] <= a <= r.value[1]:
            self.add(W, f"The abstract has {a} words. {r.text}.", "Length", "guideline", self.p.main, url=r.url)
        if self.lim.max_words and total > self.lim.max_words:
            self.add(E, f"The manuscript has {total} words. The limit is {self.lim.max_words}.", "Length", "guideline", self.p.main)
        if self.lim.max_pages and st["pages"] > self.lim.max_pages:
            self.add(E, f"The manuscript has {st['pages']} pages. The limit is {self.lim.max_pages}.", "Length", "guideline", self.p.main)

    def _files(self) -> None:
        for d in self.p.deps():
            if d.path is None and d.kind in ("tex", "bib", "other") and d.ref not in ("IEEEabrv", "IEEEfull") and not self.find(d.ref + ".bib"):
                self.add(E, f"File not found: {d.ref}", "Files", "general", d.file, self.p.parsed(d.file)[0].line_of(d.pos), code="missing-file")
        text = " ".join(self.p.text(f) for f in self.p.tex_files())
        if re.search(r"supplement(ary|al) (material|information|data|file)", text, re.I) and not any("supp" in f.stem.lower() for f in self.p.files()):
            self.add(W, "The text mentions supplementary material, but no such file is in the project", "Files", "general", self.p.main)


def _between(n, top):
    for a in n.ancestors():
        if a is top:
            return
        yield a


def check(proj: Project, find=lambda n: None, build=None, template: Path | None = None, sample: str = "", limits: Limits | None = None) -> Compliance:
    pr = analyse(template, find, template / sample if sample else None) if template else None
    return Checker(proj, find, build, pr, limits).run()


def report_html(c: Compliance, name: str) -> str:
    from ..convert.report import CSS

    e = html.escape
    o = [f"<!DOCTYPE html><html lang='en'><meta charset='utf-8'><title>Compliance report</title><style>{CSS}</style><main><h1>Compliance report</h1><div class='sub'>{e(name)}, class {e(c.cls)}</div><div class='sum'>"]
    o += [f"<div><span class='sub'>{k.capitalize()}</span><b>{v}</b></div>" for k, v in {"errors": c.count(E), "warnings": c.count(W), "recommendations": c.count(I), **c.stats}.items()]
    o.append("</div><p class='sub'>Rules marked Publisher guideline are general guidance. Always check the guide for authors of your journal.</p>")
    for sev, title in ((E, "Errors"), (W, "Warnings"), (I, "Recommendations")):
        rows = [d for d in c.findings if d.severity == sev]
        if rows:
            o.append(f"<h2>{title}</h2><table><tr><th>Area<th>Finding<th>Where<th>Rule from</tr>")
            for d in rows:
                src = SOURCES[d.data["origin"]]
                o.append(f"<tr><td>{e(d.data['area'])}<td>{e(d.message)}{'<div class=sub>' + e(d.hint) + '</div>' if d.hint else ''}<td>{e(Path(d.file).name if d.file else '')}{':' + str(d.line) if d.line else ''}<td>"
                         + (f"<a href='{e(d.data['url'])}'>{src}</a>" if d.data.get("url") else src) + "</tr>")
            o.append("</table>")
    return "".join(o) + "</main></html>"
