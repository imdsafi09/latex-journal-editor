"""The conversion workflow: analyse, plan, convert, build and repair, validate, report."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import APP_NAME, __version__
from ..biblio.bibtex import biblatex_to_bibtex
from ..build.engine import Builder, BuildResult
from ..core import paths
from ..core.diagnostics import Severity
from ..core.fsutil import read_text, sha256, write_text
from ..core.process import CancelToken
from ..latex import specs
from ..latex.edits import Edit, apply
from ..latex.parser import parse, parse_body, to_plain
from ..project.archive import export_zip, import_any, is_artifact
from ..project.model import IMAGE_EXTS, Project
from ..templates.unpack import unpack
from ..texenv.detect import Distribution
from . import transforms
from .integrity import IntegrityReport, compare
from .manuscript import TITLES, Manuscript, read
from .template import DIALECT_NAMES, Fact, TemplateProfile, analyse, read_class
from .writers import Front

Progress = Callable[[str, int, int], None]

# Packages that set the look of the old journal. The new class decides this now.
LAYOUT_PACKAGES = {
    "geometry": "page layout", "a4wide": "page layout", "fullpage": "page layout", "setspace": "line spacing", "fancyhdr": "headers", "titlesec": "headings", "sectsty": "headings",
    "times": "font", "mathptmx": "font", "newtxtext": "font", "newtxmath": "font", "txfonts": "font", "helvet": "font", "courier": "font", "palatino": "font", "lmodern": "font",
    "libertine": "font", "flushend": "column balancing", "balance": "column balancing", "lineno": "line numbers", "authblk": "author block", "stfloats": "float placement",
    "dblfloatfix": "float placement", "indentfirst": "paragraphs", "parskip": "paragraphs", "orcidlink": "author block", "titling": "title block", "abstract": "abstract format", "cuted": "column switching",
}
BIB_PACKAGES = {"natbib", "cite", "biblatex", "citesort", "apacite", "har2nat"}
THEOREM_TITLES = {"theorem": "Theorem", "lemma": "Lemma", "corollary": "Corollary", "proposition": "Proposition", "definition": "Definition", "remark": "Remark", "example": "Example",
                  "conjecture": "Conjecture", "claim": "Claim", "assumption": "Assumption", "axiom": "Axiom", "note": "Note", "problem": "Problem", "question": "Question", "case": "Case"}
# Where a command or environment comes from, for repairs.
PROVIDERS = {
    "toprule": "booktabs", "midrule": "booktabs", "bottomrule": "booktabs", "cmidrule": "booktabs", "addlinespace": "booktabs", "multirow": "multirow", "includegraphics": "graphicx",
    "resizebox": "graphicx", "text": "amsmath", "eqref": "amsmath", "mathbb": "amssymb", "mathfrak": "amssymb", "mathscr": "mathrsfs", "SI": "siunitx", "si": "siunitx", "num": "siunitx",
    "qty": "siunitx", "url": "url", "href": "hyperref", "textcolor": "xcolor", "color": "xcolor", "cref": "cleveref", "Cref": "cleveref", "autoref": "hyperref", "subfloat": "subfig",
    "subcaption": "subcaption", "bm": "bm", "boldsymbol": "amsmath", "dfrac": "amsmath", "tfrac": "amsmath", "binom": "amsmath", "operatorname": "amsmath", "DeclareMathOperator": "amsmath",
    "lstinline": "listings", "makecell": "makecell", "adjustbox": "adjustbox", "hl": "soul", "sout": "ulem", "uline": "ulem", "ding": "pifont", "checkmark": "amssymb", "xspace": "xspace",
    "qedhere": "amsthm", "qed": "amsthm", "theoremstyle": "amsthm", "FloatBarrier": "placeins", "textdegree": "textcomp", "degree": "gensymb", "citep": "natbib", "citet": "natbib",
    "captionof": "caption", "lettrine": "lettrine", "tnote": "threeparttable", "rowcolor": "colortbl", "cellcolor": "colortbl", "newtheorem*": "amsthm", "hdashline": "arydshln",
}
ENV_PROVIDERS = {
    "align": "amsmath", "align*": "amsmath", "gather": "amsmath", "multline": "amsmath", "split": "amsmath", "cases": "amsmath", "bmatrix": "amsmath", "pmatrix": "amsmath",
    "tabularx": "tabularx", "longtable": "longtable", "algorithm": "algorithm", "algorithmic": "algpseudocode", "subfigure": "subcaption", "subtable": "subcaption", "lstlisting": "listings",
    "proof": "amsthm", "tikzpicture": "tikz", "axis": "pgfplots", "threeparttable": "threeparttable", "tablenotes": "threeparttable", "adjustbox": "adjustbox", "wrapfigure": "wrapfig",
    "multicols": "multicol", "minted": "minted", "sidewaystable": "rotating", "sidewaysfigure": "rotating", "landscape": "pdflscape", "IEEEeqnarray": "IEEEtrantools", "comment": "comment",
    "subequations": "amsmath", "aligned": "amsmath", "dcases": "mathtools", "Verbatim": "fancyvrb", "acronym": "acronym", "appendices": "appendix",
}


@dataclass
class PlanItem:
    id: str
    area: str  # Class, Front matter, Packages, Citations, Body, Back matter, Files, Review
    text: str
    detail: str = ""
    where: str = ""
    optional: bool = False
    enabled: bool = True
    review: bool = False


@dataclass
class Plan:
    items: list[PlanItem] = field(default_factory=list)

    def add(self, *a, **k) -> None:
        self.items.append(PlanItem(*a, **k))

    def on(self, id: str) -> bool:
        return next((i.enabled for i in self.items if i.id == id), True)


@dataclass
class Conversion:
    out: Path
    main: Path
    plan: Plan
    ms: Manuscript
    profile: TemplateProfile
    actions: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)
    build: BuildResult | None = None
    original_build: BuildResult | None = None
    integrity: IntegrityReport | None = None
    source_intact: bool = True
    extras: list[str] = field(default_factory=list)
    zip: Path | None = None
    report: Path | None = None


# A class that loads the package algorithm has already taken these names.
_FREE_ALGORITHM = "\n".join(["\\makeatletter", *(f"\\expandafter\\let\\csname {n}\\endcsname\\@undefined" for n in ("algorithm", "endalgorithm", "algorithm*", "endalgorithm*", "listofalgorithms")), "\\makeatother"])


def doubled_words(pdf: Path) -> list[str]:
    """Some classes print "Appendix A" for a reference, so "Appendix~\\ref{x}" shows the word twice. The text is the author's, so this is only reported."""
    from ..core.pdfium import page_texts

    try:
        text = " ".join(" ".join(page_texts(Path(pdf).read_bytes())).split())
    except Exception:
        return []
    return [f"The PDF says \"{w} {w}\", because the new class adds this word to references itself. Delete it from the text before \\ref."
            for w in ("Appendix", "Section", "Figure", "Fig.", "Table") if re.search(rf"\b{re.escape(w)} {re.escape(w)} [A-Z\d]", text)]


def _remove(folder: Path) -> None:
    def writable(fn, p, _):  # copies of read-only files cannot be deleted on Windows
        try:
            os.chmod(p, stat.S_IWRITE)
            fn(p)
        except OSError:
            pass

    shutil.rmtree(folder, onexc=writable)


def remove_old_work(days: float = 2) -> None:
    """Work copies are deleted after each conversion. After a crash they are still there: they hold unpublished text, so they go too."""
    for d in paths.sub("conversions").iterdir():
        try:
            if re.match(r"\d{8}-\d{6}-\d{6}-", d.name) and d.is_dir() and not d.is_symlink() and time.time() - d.stat().st_mtime > days * 86400:
                _remove(d)
        except OSError:
            continue


class Converter:
    """One conversion. The source folder is only ever read."""

    def __init__(self, source: Path, template: Path, dist: Distribution | None = None, *, work: Path | None = None, sample: Path | None = None,
                 progress: Progress = lambda m, i, n: None, token: CancelToken | None = None,
                 on_missing: Callable[[list[str]], list[str]] | None = None, main: str = ""):
        self.dist, self.progress, self.token, self.on_missing = dist, progress, token or CancelToken(), on_missing
        self.source, self.template = Path(source).resolve(), Path(template).resolve()
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self._own_work = work is None
        if work is None:
            remove_old_work()
        self.work = Path(work or tempfile.mkdtemp(prefix=stamp + "-", dir=paths.sub("conversions")))
        self._sample = sample
        self._main = main
        self.ms: Manuscript | None = None
        self.pr: TemplateProfile | None = None
        self.plan: Plan | None = None
        self._before = self._fingerprint()

    def _fingerprint(self) -> dict[str, str]:
        s = self.source
        if s.is_file():
            return {s.name: sha256(s)}
        return {p.relative_to(s).as_posix(): sha256(p) for p in Project(s).files() if p.stat().st_size < 500 << 20}

    def cleanup(self) -> None:
        """Delete the work copy of the manuscript. The converted project stays; the PDF of the original goes."""
        if self._own_work:
            _remove(self.work)

    def _step(self, msg: str, i: int) -> None:
        if self.token.cancelled:
            raise InterruptedError("cancelled")
        self.progress(msg, i, 8)

    # -- analysis ----------------------------------------------------------
    def analyse(self) -> Plan:
        self._step("Reading the manuscript", 1)
        src = self.work / "source"
        root = import_any(self.source, src)
        self.src_proj = Project(root, root / self._main if self._main else None)
        if self.source.is_file() and self.source.suffix.lower() in (".tex", ".ltx"):
            self.src_proj = Project(root, root / self.source.name)
        if not self.src_proj.main:
            raise ValueError("No main .tex file (with \\documentclass and \\begin{document}) was found in the manuscript")
        self.ms = read(self.src_proj)
        self._step("Reading the journal template", 2)
        troot = import_any(self.template, self.work / "template")
        if self.dist:
            unpack(troot, self.dist)
        find = self.dist.find if self.dist else (lambda n: None)
        self.pr = analyse(troot, find, troot / self._sample if self._sample else None)
        if self.dist:
            self._probe_columns(troot)
        self.src_info = read_class(self._local(self.src_proj, self.ms.cls + ".cls") or find(self.ms.cls + ".cls"), self.ms.cls, find)
        self._step("Comparing both", 3)
        self.plan = self._make_plan()
        return self.plan

    def _probe_columns(self, troot: Path) -> None:
        """Let LaTeX say how many columns the class sets. Reading the class file can only guess."""
        pr = self.pr
        folder = self.work / "probe"
        shutil.copytree(troot, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("_build", ".galley", "*.pdf"))
        main = folder / "lje-probe.tex"
        opts = f"[{','.join(pr.options)}]" if pr.options else ""
        write_text(main, f"\\documentclass{opts}{{{pr.cls}}}\n\\begin{{document}}\n\\title{{x}}\\author{{x}}\\maketitle x\\par\n\\makeatletter\n\\typeout{{LJET \\the\\textwidth}}\\typeout{{LJEC \\the\\columnwidth}}\\typeout{{LJEF \\if@twocolumn 2\\else 1\\fi}}\nx\n\\end{{document}}\n")
        r = Builder(Project(folder, main), self.dist, timeout=60, max_passes=1, token=self.token).build(force=True)
        got = dict(re.findall(r"LJE([TCF]) ([\d.]+)", r.log or ""))
        if len(got) < 3:
            pr.unsure.append(f"The number of columns ({pr.columns}) was read from the class file; LaTeX could not confirm it")
            return
        n = 2 if pr.columns == 2 or got["F"] == "2" or float(got["C"]) < 0.7 * float(got["T"]) else 1
        pr.columns = n
        pr.facts = [f for f in pr.facts if f.key != "Columns"]
        pr.facts.append(Fact("Columns", str(n), "measured with LaTeX", 1.0, "class"))

    @staticmethod
    def _local(proj: Project, name: str) -> Path | None:
        return next((p for p in proj.files() if p.name.lower() == name.lower()), None)

    def _texts(self) -> list[str]:
        ms = self.ms
        return [ms.body, ms.appendix, ms.abstract, *(b.text for b in ms.back), *(self.src_proj.text(p) for p in ms.flat.kept), *(s for _, s in ms.preamble)]

    def _make_plan(self) -> Plan:
        ms, pr, pl = self.ms, self.pr, Plan()
        self.used_cmds, self.used_envs = set(), set()
        for t in self._texts():
            d = parse_body(t, ms.doc)
            self.used_cmds |= transforms.commands_used(d)
            self.used_envs |= transforms.envs_used(d)

        pl.add("class", "Class", f"{ms.cls or 'unknown'} becomes {pr.cls}", f"Options: {', '.join(pr.options) or 'none'}")
        pl.add("columns", "Class", f"{ms.two_column + 1} column{'s' if ms.two_column else ''} become{'' if ms.two_column else 's'} {pr.columns}" if (ms.two_column + 1) != pr.columns else f"Stays at {pr.columns} column{'s' if pr.columns > 1 else ''}")
        pl.add("title", "Front matter", f"Title: {to_plain(ms.title)}")
        pl.add("authors", "Front matter", f"{len(ms.authors)} author{'s' * (len(ms.authors) != 1)}, {len(ms.affiliations)} affiliation{'s' * (len(ms.affiliations) != 1)}, written in the {DIALECT_NAMES[pr.dialect]} format",
               "; ".join(f"{a.plain}{' (corresponding)' if a.corresponding else ''}: {', '.join(x.line() for x in ms.affiliations if x.id in a.affs) or 'no affiliation'}" for a in ms.authors))
        if ms.abstract:
            pl.add("abstract", "Front matter", f"Abstract moves to \\{'begin{' if pr.abstract[0] == 'env' else ''}{pr.abstract[1]}{'}' if pr.abstract[0] == 'env' else ''}")
        if ms.keywords:
            pl.add("keywords", "Front matter", f"{len(ms.keywords)} keywords")

        for name, opts, _ in ms.packages:
            act, why = self._package_action(name, opts)
            if act != "keep":
                pl.add(f"pkg:{name}", "Packages", f"{name}: {why}", optional=act == "drop" and name in LAYOUT_PACKAGES)
        kept = [n for n, o, _ in ms.packages if self._package_action(n, o)[0] == "keep"]
        if kept:
            pl.add("pkg-keep", "Packages", f"{len(kept)} packages are kept", ", ".join(kept))
        if n := sum(k == "definition" for k, _ in ms.preamble):
            pl.add("macros", "Packages", f"{n} author macros and theorem definitions are kept")
        if n := sum(k == "layout" for k, _ in ms.preamble):
            pl.add("layout", "Packages", f"{n} layout settings of the old journal are left out", "; ".join(s.strip() for k, s in ms.preamble if k == "layout"), optional=True)

        cites = self.used_cmds & (specs.CITE - {"nocite"})
        if ms.bib_files or ms.bib_inline:
            how = "author and year" if pr.bib_mode == "authoryear" else "numbers"
            if ms.bib_inline and not ms.bib_files:
                pl.add("bib", "Citations", "The reference list is typed by hand (thebibliography) and is kept as it is", "Its format cannot follow the new style automatically. A .bib file would allow that.", review=True)
            else:
                pl.add("bib", "Citations", f"Bibliography style {ms.bib_style or 'biblatex' if ms.biblatex else ms.bib_style or 'unknown'} becomes {pr.bib_style or 'the style built into the class'} ({how})",
                       "Commands used: " + ", ".join("\\" + c for c in sorted(cites)))
        if ms.two_column and pr.columns == 1:
            pl.add("floats", "Body", "Full-width figures and tables become normal ones", optional=True)
        elif not ms.two_column and pr.columns == 2:
            pl.add("floats", "Body", "Figures and tables too wide for one column span both columns", "Tables are measured again after the first build", optional=True)
        if ms.appendix:
            pl.add("appendix", "Back matter", f"The appendix uses {'\\begin{' + pr.appendix[1] + '}' if pr.appendix[0] == 'env' else '\\' + pr.appendix[1]}")
        for b in ms.back:
            pl.add(f"back:{b.kind}", "Back matter", f"{to_plain(b.title)} is moved to its place in the new template")
        if ms.funding and pr.dialect not in ("ieee-journal", "ieee-conf"):
            pl.add("funding", "Back matter", "The funding note from the title page becomes a Funding section", " ".join(ms.funding))
        if ms.bios:
            pl.add("bios", "Back matter", f"{len(ms.bios)} author biographies " + ("are kept" if pr.bio_env else "are saved to extras/author-biographies.tex, because the template has none"))
        for x, name in ((ms.highlights, "highlights"), (ms.graphical_abstract, "graphical_abstract")):
            if x and not getattr(pr, name):
                pl.add(name, "Front matter", f"The new template has no {name.replace('_', ' ')}: saved in the extras folder")
        for d in ms.dropped:
            pl.add("dropped", "Front matter", f"Left out: {d.what[:1].lower()}{d.what[1:]} ({d.why})", d.text)
        if pr.dialect != "ieee-journal" and (grades := [f"{a.name}: {a.membership}".replace("~", " ") for a in ms.authors if a.membership]):
            pl.add("dropped", "Front matter", "Left out: membership grades of the authors (the new template has no place for them)", "; ".join(grades))
        for s in (*ms.unsure, *pr.unsure):
            pl.add("unsure", "Review", s, review=True)
        have = {b.kind for b in ms.back} | ({"credit"} if any(a.credit for a in ms.authors) else set())
        for k, t in pr.declarations:
            if k not in have:
                pl.add("missing", "Review", f"The template shows \"{t}\", but the manuscript has no such statement", review=True)
                have.add(k)
        return pl

    def _package_action(self, name: str, opts: str) -> tuple[str, str]:
        pr = self.pr
        local = self._local(self.src_proj, name + ".sty") is not None
        if name in BIB_PACKAGES:
            return "bib", "citations are set up for the new style"
        if name == "algorithm2e" and "algorithm2e" in pr.info.packages:
            return "class", "already loaded by the class"
        if name in transforms.CONFLICTS.get(pr.cls, ()):
            return "drop", "left out, because the new class does not work with it"
        if pr.cls == "IEEEtran" and name in ("caption", "subcaption"):
            if not transforms.needs_caption_package(self.ms.doc):
                return "drop", "left out, because it overrides the captions of the journal"
            return "keep", "kept, because the text uses its commands"
        if name in LAYOUT_PACKAGES:
            return "drop", f"left out, because the new class sets the {LAYOUT_PACKAGES[name]}"
        if name in pr.info.packages:
            if opts and opts != pr.info.packages[name]:
                return "class", f"loaded by the class; the options [{opts}] are passed to it"
            return "class", "already loaded by the class"
        if name == "IEEEtrantools" and pr.cls == "IEEEtran":
            return "class", "already part of the class"
        if name.startswith("IEEE") and name != "IEEEtrantools" and not local:
            return "drop", "belongs to the IEEE class"
        return "keep", "kept"

    # -- conversion --------------------------------------------------------
    def convert(self, out: Path, *, build: bool = True, compile_original: bool = True, make_zip: bool = True) -> Conversion:
        if self.plan is None:
            self.analyse()
        out = Path(out).resolve()
        src_dir = self.source if self.source.is_dir() else self.source.parent
        if out == src_dir or (self.source.is_dir() and out.is_relative_to(self.source)):
            raise ValueError("The converted project must go to a folder outside the original manuscript")
        if out.exists() and any(out.iterdir()):
            raise FileExistsError(f"{out} is not empty")
        out.mkdir(parents=True, exist_ok=True)
        self._step("Writing the new project", 4)
        ms, pr = self.ms, self.pr
        c = Conversion(out, out / "main.tex", self.plan, ms, pr)
        if any(n.lower() in ("main.tex",) for n in (Path(v).name for v in ms.flat.kept.values())):
            c.main = out / "manuscript.tex"
        self.c = c
        self.cx = transforms.Context(
            ms.cls, pr.cls, 2 if ms.two_column else 1, pr.columns, pr.dialect, pr.natbib, pr.bib_mode, pr.biblatex is not None,
            any(n == "natbib" for n, _, _ in ms.packages) or "natbib" in self.src_info.packages, ms.biblatex, pr.info.commands, pr.info.envs,
            off={i.id for i in self.plan.items if not i.enabled},
        )
        self.cx.subfloats = "subcaption" in transforms.CONFLICTS.get(pr.cls, ()) or pr.cls == "IEEEtran" and not transforms.needs_caption_package(ms.doc)
        if pr.cls == "IEEEtran" and not self.cx.subfloats and any(n in ("caption", "subcaption") for n, _, _ in ms.packages):
            c.review.append("The caption package overrides the caption style of IEEE. The text uses its commands, so it was kept. IEEE asks for captions made by the class.")
        self._decide_citations()
        self._copy_files()
        text = self._compose()
        write_text(c.main, text)
        c.actions += [f"{k} ({n} time{'s' * (n != 1)})" for k, n in self.cx.counts.items()]
        c.review += list(dict.fromkeys(self.cx.review))
        proj = Project(out, c.main)
        proj.config.main = c.main.name
        proj.config.engine = "auto"
        proj.config.save(out)

        if build and self.dist:
            self._step("Building the new project", 5)
            self._build_and_repair(proj)
            if compile_original:
                self._step("Building the original for comparison", 6)
                c.original_build = Builder(self.src_proj, self.dist, token=self.token, on_missing=self.on_missing).build()
            c.review += doubled_words(c.build.pdf) if c.build and c.build.pdf else []
        self._step("Checking that nothing was lost", 7)
        c.integrity = compare(self.src_proj, Project(out, c.main), title=ms.title, authors=[a.name for a in ms.authors], dropped=self._dropped_texts(), added=self.added, extras=self.extra_texts)
        c.source_intact = self._fingerprint() == self._before
        for ch in c.integrity.checks:
            if not ch.ok:
                c.review.append(f"Integrity check \"{ch.name}\": " + "; ".join(x for x in (f"missing {ch.missing[:8]}" if ch.missing else "", f"added {ch.added[:8]}" if ch.added else "") if x))
        if c.build:
            for d in c.build.diagnostics:
                if d.code in ("undefined-citation", "undefined-ref", "missing-entry") or d.severity == Severity.ERROR:
                    c.review.append(f"{d.message}" + (f" ({Path(d.file).name}:{d.line})" if d.file else ""))
        c.review = list(dict.fromkeys([*(i.text for i in self.plan.items if i.review), *c.review]))
        self._step("Writing the report", 8)
        from .report import write_reports

        c.report = write_reports(c, self.src_proj)
        if make_zip:
            c.zip = out.parent / f"{out.name}.zip"
            export_zip(out, c.zip)
        return c

    def _dropped_texts(self) -> list[str]:
        ms = self.ms
        out = [d.text for d in ms.dropped]
        doc = ms.doc
        # Wording around names in \thanks ("are with the") is replaced by structure.
        for m in doc.macros("thanks", "IEEEmembership", "cortext", "fntext", "corres", "institute", "corresp", "tnotetext", "textbf", "titlenote", "IEEEcompsocitemizethanks", "copyrightnote"):
            if m.name == "textbf" and not re.match(r"\s*(key ?words|index terms)", m.arg(), re.I):
                continue
            out.append(m.arg())
        # Names are compared on their own; "and" between them belongs to no name.
        out += [m.src for m in doc.macros("author", "Author")]
        # Structured affiliations: key names and values; the values are checked as affiliation text.
        out += [re.sub(r"\s*=\s*", " ", m.mand[-1].inner) for m in doc.macros("affiliation", "affil", "address") if m.mand]
        for k, s in ms.preamble:
            if k in ("other", "setup"):
                out.append(s)
        for a in ms.authors:
            out += [a.name, *(a.emails), a.orcid, a.url, a.membership]
        out += [x.line() for x in ms.affiliations for _ in ms.authors] + [ms.title, ms.short_title] * 2
        out += [b.title for b in ms.back] + [b.name for b in ms.bios]
        return out

    # -- citations ---------------------------------------------------------
    def _decide_citations(self) -> None:
        ms, pr, cx = self.ms, self.pr, self.cx
        self.bib_lines: list[str] = []
        cites = self.used_cmds & specs.CITE
        names = {transforms.BIBLATEX_TO_NATBIB.get(c, c) for c in cites}
        needs_natbib = bool(names & transforms.TEXTUAL)
        self.style = pr.bib_style
        if pr.biblatex is not None:
            opt = f"[{pr.biblatex}]" if pr.biblatex else ""
            self.bib_lines.append(f"\\usepackage{opt}{{biblatex}}")
            return
        if pr.natbib:
            cx.use_natbib = True
            if "natbib" not in pr.info.packages:
                o = pr.sample_packages.get("natbib", "")
                self.bib_lines.append(f"\\usepackage{f'[{o}]' if o else ''}{{natbib}}")
            return
        if needs_natbib:
            # The text prints author names through \citet, so natbib must stay.
            cx.use_natbib = True
            self.bib_lines.append("\\usepackage[numbers,sort&compress]{natbib}" if pr.bib_mode == "numeric" else "\\usepackage{natbib}")
            repl = {"IEEEtran": "IEEEtranN", "plain": "plainnat", "unsrt": "unsrtnat", "abbrv": "abbrvnat"}
            if self.style in repl and (not self.dist or self.dist.find(repl[self.style] + ".bst")):
                self.style = repl[self.style]
            if "cite" in pr.info.packages:
                cx.review.append("The class loads the cite package, which clashes with natbib. Check the citations.")
            self.c.notes.append("The text uses \\citet or \\citeauthor, which print author names. natbib is loaded with numbered citations so that the wording stays the same.")
        elif any(n == "cite" for n, _, _ in ms.packages) or pr.dialect.startswith("ieee"):
            if "cite" not in pr.info.packages:
                self.bib_lines.append("\\usepackage{cite}")

    # -- files -------------------------------------------------------------
    def _copy_files(self) -> None:
        ms, pr, out = self.ms, self.pr, self.c.out
        base = self.src_proj.main.parent
        self.copied: dict[Path, str] = {}
        taken: dict[str, Path] = {}

        def put(p: Path) -> None:
            if p in self.copied:
                return
            rel = re.sub(r"^(\.\./)+", "", Path(os.path.relpath(p, base)).as_posix())
            if rel.lower() in taken and sha256(taken[rel.lower()]) != sha256(p):
                self.cx.review.append(f"Two different files are called {rel}. Check the second one: {p}")
            taken[rel.lower()] = p
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out / rel)
            self.copied[p] = rel

        for p in pr.support:
            shutil.copy2(p, out / p.name)
            taken[p.name.lower()] = p
        needed = {n for n, o, _ in ms.packages if self._package_action(n, o)[0] == "keep"}
        for d in self.src_proj.deps():
            if not d.path:
                self.cx.review.append(f"File not found in the original: {d.ref}")
            elif d.kind in ("image", "other"):
                put(d.path)
            elif d.kind == "style" and d.path.suffix == ".sty" and d.path.stem in needed:
                put(d.path)
                self.c.notes.append(f"The local package {d.path.name} was copied")
        # Images named through macros, and supplementary files
        for p in self.src_proj.files():
            low = p.name.lower()
            if "supplement" in low and not is_artifact(p) and p.suffix.lower() not in (".tex",):
                put(p)
            elif p.suffix.lower() == ".eps" and p.with_suffix(".pdf") in self.copied:
                put(p)
        self.bibs: list[str] = []
        for name in ms.bib_files:
            p = self.src_proj._candidate(name + ".bib", base)
            if not p:
                if not (self.dist and self.dist.find(name + ".bib")):
                    self.cx.review.append(f"Bibliography file {name}.bib was not found")
                self.bibs.append(name)
                continue
            put(p)
            rel = self.copied[p]
            if ms.biblatex and pr.biblatex is None:
                new, n = biblatex_to_bibtex(read_text(p))
                if n:
                    write_text(out / rel, new)
                    self.c.notes.append(f"{n} entries in {rel} use biblatex field names; the copy uses the BibTeX names (journaltitle is journal, date is year)")
            self.bibs.append(rel[:-4])
        skipped = [self.src_proj.rel(p) for p in self.src_proj.unused_images()]
        if skipped:
            self.c.notes.append("Images the manuscript does not use were not copied: " + ", ".join(skipped[:20]))

    # -- composing ----------------------------------------------------------
    def _tr(self, s: str) -> str:
        return transforms.run(s, self.ms.doc, self.cx) if s.strip() else s

    def _compose(self) -> str:
        ms, pr = self.ms, self.pr
        self.added: list[str] = []
        self.extra_texts: list[str] = []
        front = Front(ms, pr)
        # Transform every part first: the rules decide which packages are needed.
        ms_abs, ms.abstract = ms.abstract, self._tr(ms.abstract)
        front_text = front.write()
        ms.abstract = ms_abs
        body, appendix = self._tr(ms.body), self._tr(ms.appendix)
        for p, name in ms.flat.kept.items():
            new = self._tr(self.src_proj.text(p))
            rel = re.sub(r"^(\.\./)+", "", Path(os.path.relpath(p, self.src_proj.main.parent)).as_posix())
            write_text(self.c.out / rel, new)
        back = {b.kind: b for b in ms.back}
        back_text = self._back_matter(front, back)
        self.c.review += front.review
        self.c.notes += front.notes

        pre, definitions = self._preamble()
        head = [f"% Converted by {APP_NAME} {__version__} from {ms.cls} to {pr.cls}.", "% The original manuscript was not changed. See conversion-report.html for all changes.",
                "% Points that need your attention are listed in the report under \"To review\"."]
        o = [*head, *self.pass_options, f"\\documentclass{'[' + ','.join(pr.options) + ']' if pr.options else ''}{{{pr.cls}}}", ""]
        o += [*pre, "", *definitions, "\\begin{document}", "", front_text.rstrip(), "", body.rstrip(), ""]
        bib = self._bib_text()
        sections = {
            "back": back_text, "bib": bib,
            "appendix": (f"\\begin{{{pr.appendix[1]}}}\n{appendix.rstrip()}\n\\end{{{pr.appendix[1]}}}" if pr.appendix[0] == "env" else f"\\{pr.appendix[1]}\n{appendix.rstrip()}") if appendix.strip() else "",
            "bio": self._bio_text(),
        }
        if pr.dialect == "sn" and (sections["back"] or appendix.strip()):
            sections["back"] = "\\backmatter\n\n" + sections["back"] if "backmatter" in pr.info.commands else sections["back"]
        for k in pr.back_order:
            if sections[k].strip():
                o += [sections[k].rstrip(), ""]
        o += ["\\end{document}", ""]
        self._extras_files()
        self.added += [front_text]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(o))

    def _back_matter(self, front: Front, back: dict) -> str:
        ms, pr = self.ms, self.pr
        out = []
        funding = " ".join(ms.funding)
        if funding and "funding" not in front.placed:
            if "funding" in back:
                back["funding"].text += "\n\n" + funding
            else:
                from .manuscript import BackSection

                ms.back.append(b := BackSection("funding", TITLES["funding"], funding))
                self.added.append(TITLES["funding"])
                back["funding"] = b
        cred = [a for a in ms.authors if a.credit]
        if cred and "credit" not in front.placed and "credit" not in back:
            from .manuscript import BackSection

            ms.back.append(BackSection("credit", TITLES["credit"], " ".join(f"\\textbf{{{a.name}:}} {a.credit.rstrip('.')}." for a in cred)))
            self.added += [TITLES["credit"], *(a.name for a in cred)]
        elif cred and pr.dialect == "cas":
            out.append("\\printcredits\n")
        mdpi = {"funding": "funding", "credit": "authorcontributions", "conflict": "conflictsofinterest", "data": "dataavailability", "acknowledgments": "acknowledgments"}
        if pr.dialect == "ieee-journal" and len(ms.back) > 1:
            ms.back.sort(key=lambda b: b.kind == "acknowledgments")
        for b in ms.back:
            t = self._tr(b.text)
            if not t.strip() and b.kind != "acknowledgments":
                continue
            if pr.dialect == "mdpi" and b.kind in mdpi and mdpi[b.kind] in pr.info.commands:
                out.append(f"\\{mdpi[b.kind]}{{{t}}}\n")
                continue
            if b.kind == "acknowledgments":
                kind, name = pr.ack
                if kind == "env":
                    out.append(f"\\begin{{{name}}}\n{t}\n\\end{{{name}}}\n")
                    continue
                if kind == "cmd" and name != "bmhead":
                    out.append(f"\\{name}{{{t}}}\n")
                    continue
                title = name if kind == "section" else b.title
                self.added.append(title)
            else:
                title = b.title
            cmd = "\\bmhead" if pr.dialect == "sn" and "bmhead" in pr.info.commands else "\\section*"
            out.append(f"{cmd}{{{title}}}\n{t}\n")
        return "\n".join(out)

    def _bib_text(self) -> str:
        ms, pr = self.ms, self.pr
        if ms.bib_inline and not ms.bib_files:
            return self._tr(ms.bib_inline)
        if not self.bibs:
            return ""
        if pr.biblatex is not None:
            return "\\printbibliography"
        return (f"\\bibliographystyle{{{self.style}}}\n" if self.style else "") + f"\\bibliography{{{','.join(self.bibs)}}}"

    def _bio_text(self) -> str:
        ms, pr = self.ms, self.pr
        if not ms.bios:
            return ""
        if pr.bio_env == "IEEEbiography":
            out = []
            for b in ms.bios:
                out.append(f"\\begin{{IEEEbiography}}[{b.photo}]{{{b.name}}}\n{b.text}\n\\end{{IEEEbiography}}" if b.photo else f"\\begin{{IEEEbiographynophoto}}{{{b.name}}}\n{b.text}\n\\end{{IEEEbiographynophoto}}")
            return "\n\n".join(out)
        if pr.bio_env == "bio":
            return "\n\n".join(f"\\bio{{{b.photo if '{' not in b.photo else ''}}}\n{b.name} {b.text}\n\\endbio" for b in ms.bios)
        t = "\n\n".join(f"\\textbf{{{b.name}}} {b.text}" for b in ms.bios) + "\n"
        write_text(self.c.out / "extras/author-biographies.tex", t)
        self.c.extras.append("extras/author-biographies.tex")
        self.extra_texts += [t]
        return ""

    def _extras_files(self) -> None:
        ms, pr = self.ms, self.pr
        if ms.highlights and not pr.highlights:
            t = "".join(f"\\item {h}\n" for h in ms.highlights)
            write_text(self.c.out / "extras/highlights.tex", t)
            self.c.extras.append("extras/highlights.tex")
            self.extra_texts.append(t)
        if ms.graphical_abstract and not pr.graphical_abstract:
            write_text(self.c.out / "extras/graphical-abstract.tex", ms.graphical_abstract + "\n")
            self.c.extras.append("extras/graphical-abstract.tex")
            self.extra_texts.append(ms.graphical_abstract)

    def _preamble(self) -> tuple[list[str], list[str]]:
        ms, pr, cx = self.ms, self.pr, self.cx
        self.pass_options: list[str] = []
        lines: list[str] = []
        have = set(pr.info.packages)
        if pr.preamble:
            lines += ["% From the journal template", *pr.preamble, ""]
            for s in pr.preamble:
                have |= set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]*)\}", s))
        if pr.cls == "oup-authoring-template":
            lines += ["\\providecommand{\\footnotesize}{\\fontsize{7.5bp}{9.5bp}\\selectfont} % missing in some variants of the class"]
        lines += self.bib_lines
        pk: list[str] = []
        for name, opts, _ in ms.packages:
            act, why = self._package_action(name, opts)
            if name in have and act == "keep":
                continue
            if act == "drop" and name in LAYOUT_PACKAGES and not self.plan.on(f"pkg:{name}"):
                act = "keep"  # the user wants it
            if act == "class" and opts and opts != pr.info.packages.get(name):
                self.pass_options.append(f"\\PassOptionsToPackage{{{opts}}}{{{name}}}")
            if act == "keep":
                if name == "algorithm2e" and "algorithm" in pr.info.packages:
                    pk.append(_FREE_ALGORITHM)
                    self.c.actions.append("The algorithm environment of the class is replaced by the one of algorithm2e, which the manuscript uses")
                pk.append(f"\\usepackage{'[' + opts + ']' if opts else ''}{{{name}}}")
                if name == "algorithm" and pr.dialect == "revtex":
                    pk.append("\\makeatletter\\def\\ftype@algorithm{8}\\makeatother % REVTeX and the float package disagree about this number")
                have.add(name)
            elif act == "drop":
                self.c.actions.append(f"Package {name} {why}")
        # Things the old class gave for free
        needs = set(cx.needs)
        for u, table in ((self.used_cmds, PROVIDERS), (self.used_envs, ENV_PROVIDERS)):
            for x in u:
                p = table.get(x)
                if p and p not in have and p in self.src_info.packages and x not in pr.info.commands and x not in pr.info.envs:
                    needs.add(p)
        if needs & {"amsmath"} and "mathtools" in have:
            needs.discard("amsmath")
        for p in sorted(needs - have):
            if p not in BIB_PACKAGES:
                pk.append("\\usepackage[caption=false,font=footnotesize]{subfig}" if p == "subfig" and pr.cls == "IEEEtran" else f"\\usepackage{{{p}}}")
                self.c.actions.append(f"Package {p} added, because the text needs it and the new class does not load it")
        # cleveref and hyperref must come last
        late = lambda s: 2 if "{cleveref}" in s else 1 if "{hyperref}" in s else 0
        order = sorted(range(len(pk)), key=lambda i: (late(pk[i]), i))
        lines += [pk[i] for i in order]

        defs: list[str] = []
        prev_space = False
        for kind, s in ms.preamble:
            if kind == "package":
                continue
            if kind == "space":
                if not prev_space and defs and "\n" in s:
                    defs.append("\n")
                prev_space = True
                continue
            if kind == "comment":
                if defs and not prev_space and not defs[-1].endswith("\n"):
                    defs.append(" " + s)
                elif re.match(r"%+\s*[-=*%]{0,}\s*$", s) or re.search(r"template|bare_|IEEE|elsarticle|sample|https?://|\\usepackage|\\documentclass", s):
                    pass  # comments of the old template
                else:
                    defs.append(s)
                prev_space = s.endswith("\n")
                continue
            prev_space = False
            if kind == "layout" and self.plan.on("layout"):
                self.c.actions.append(f"Layout setting left out: {' '.join(s.split())[:120]}")
                continue
            if kind == "definition":
                if m := re.match(r"\\(?:sp)?newtheorem\*?\s*\{(\w+\*?)\}", s):
                    if m[1] in pr.info.theorems or m[1] in pr.info.envs or m[1] in pr.info.commands:
                        self.c.actions.append(f"Theorem definition {m[1]} left out (the class defines it)")
                        continue
                    if s.startswith("\\spnewtheorem"):
                        mm = parse(s).macro("spnewtheorem")
                        s = f"\\newtheorem{'*' if mm.star else ''}{{{mm.arg(0)}}}{{{mm.arg(1)}}}"
                name = self._defined(s)
                if name and name in pr.info.commands and s.lstrip().startswith("\\newcommand"):
                    s = s.replace("\\newcommand", "\\renewcommand", 1)
                    self.c.review.append(f"\\{name} is defined by the new class and by the manuscript. The author's version is used.")
                defs.append(self._tr(s) if "\\" in s else s)
                continue
            if kind == "setup":
                nm = re.match(r"\\([A-Za-z@]+)", s)
                nm = nm[1] if nm else ""
                if nm in self.src_info.commands and nm not in pr.info.commands and nm not in ("graphicspath",) and nm not in transforms.SOURCE_ONLY and not self._package_provides(nm):
                    self.c.actions.append(f"Setting of the old class left out: {' '.join(s.split())[:120]}")
                    continue
                s = self._tr(s)
                if not s.strip():
                    continue
            defs.append(s)
        text = re.sub(r"\n{3,}", "\n\n", "".join(d if d.startswith((" ", "\n")) or not i or defs[i - 1].endswith("\n") else "\n" + d for i, d in enumerate(defs))).strip("\n")
        out = [text, ""] if text else []
        out += self._shims()
        return lines, out

    def _package_provides(self, cmd: str) -> bool:
        return cmd in PROVIDERS or cmd in ("hypersetup", "lstset", "sisetup", "usetikzlibrary", "pgfplotsset", "tikzset", "captionsetup", "hyphenation", "crefname", "Crefname", "allowdisplaybreaks",
                                           "numberwithin", "DeclareGraphicsExtensions", "SetKwInput", "makeatletter", "makeatother", "algrenewcommand", "algnewcommand", "newacronym", "makeglossaries",
                                           "makeindex", "DeclareSIUnit", "interdisplaylinepenalty", "newcolumntype", "graphicspath")

    @staticmethod
    def _defined(s: str) -> str:
        m = re.match(r"\s*\\(?:re|provide)?(?:newcommand|command|def|DeclareRobustCommand|DeclareMathOperator)\*?\s*\{?\s*\\([A-Za-z@]+)", s)
        return m[1] if m else ""

    def _shims(self) -> list[str]:
        """Commands and theorem environments only the old class defined, still used in the text."""
        ms, pr = self.ms, self.pr
        own = set(ms.doc.defs) | set(ms.doc.env_defs) | set(ms.doc.theorems)
        out = []
        for e in sorted(self.used_envs):
            if e in self.src_info.theorems and e not in pr.info.theorems | pr.info.envs and e not in own:
                out.append(f"\\newtheorem{{{e}}}{{{THEOREM_TITLES.get(e, e.capitalize())}}}")
                self.c.actions.append(f"Theorem environment {e} defined, because the old class provided it")
        handled = set(transforms.SOURCE_ONLY) | {"IEEEPARstart", "bmhead", "botrule", "tbl", "tblwidth", "IEEEQED", "IEEEQEDhere", "IEEEQEDclosed", "IEEEQEDopen"} | specs.CITE
        special = {"Description": "\\providecommand{\\Description}[2][]{}"}
        for cmd in sorted(self.used_cmds & self.src_info.commands - pr.info.commands - own - handled):
            if cmd in special:
                out.append(special[cmd])
                self.c.review.append("\\Description (alternative text for figures) is kept in the source but has no effect in the new class")
            elif cmd in PROVIDERS or cmd in _KERNEL or len(cmd) < 2:
                continue
            elif d := self._class_def(cmd):
                out.append(d)
                self.c.review.append(f"\\{cmd} came from the class {ms.cls}. Its definition was copied to the preamble; please check it.")
        return [*(["% Provided by the old class"] if out else []), *out, ""] if out else []

    def _class_def(self, cmd: str) -> str:
        """A simple definition that does not depend on class internals."""
        i = self.src_info.text.find(f"\\newcommand{{\\{cmd}}}")
        if i < 0:
            i = self.src_info.text.find(f"\\newcommand\\{cmd}")
        if i < 0:
            return ""
        d = parse(self.src_info.text[i : i + 1500], package=True)
        m = d.children[0] if d.children else None
        if m is None or m.kind != "macro" or "@" in m.src or len(m.src) > 400 or not m.src.endswith("}"):
            return ""
        return m.src.replace("\\newcommand", "\\providecommand", 1)

    # -- build and repair ----------------------------------------------------
    def _build_and_repair(self, proj: Project) -> None:
        c = self.c
        tried: set[str] = set()
        for _ in range(12):
            b = Builder(proj, self.dist, token=self.token, on_missing=self.on_missing)
            r = b.build(force=True)
            c.build = r
            if r.cancelled:
                raise InterruptedError("cancelled")
            fix = self._repair(proj, r, tried)
            if not fix:
                break
            c.repairs.append(fix)
            proj._cache.clear()

    def _edit_main(self, f: Callable[[str], str]) -> bool:
        t = read_text(self.c.main)
        n = f(t)
        if n != t:
            write_text(self.c.main, n)
            return True
        return False

    def _add_line(self, line: str, before: str = "\\begin{document}") -> bool:
        return self._edit_main(lambda t: t.replace(before, line + "\n" + before, 1))

    def _repair(self, proj: Project, r: BuildResult, tried: set[str]) -> str:
        """One rule per call. Returns what was done, or an empty string."""
        for d in r.errors:
            m = d.message
            if x := re.search(r"Option clash for package ([\w-]+)", m):
                key = "clash:" + x[1]
                if key in tried:
                    continue
                tried.add(key)

                def fix(t: str, p: str = x[1]) -> str:
                    q = re.search(r"\\usepackage\[([^\]]*)\]\{" + re.escape(p) + r"\}\n?", t)
                    return f"\\PassOptionsToPackage{{{q[1]}}}{{{p}}}\n" + t[: q.start()] + t[q.end() :] if q else re.sub(r"\\usepackage\{" + re.escape(p) + r"\}\n?", "", t, count=1)

                if self._edit_main(fix):
                    return f"Package {x[1]} was loaded twice with different options. The options are now passed before the class."
            elif (x := re.search(r"Command \\([A-Za-z@]+)\s+already defined", m)) or (x := re.search(r"Command \\end([A-Za-z]+)\s+already defined", m)):
                name = x[1]
                key = "def:" + name
                if key in tried:
                    continue
                tried.add(key)
                if self._edit_main(lambda t, n=name: re.sub(r"\\newtheorem\*?\{" + n + r"\}[^\n]*\n", "", t)):
                    return f"Theorem {name} is already defined by the class. The second definition was removed."
                if self._edit_main(lambda t, n=name: re.sub(r"\\newcommand(\*?\s*\{?\s*\\" + n + r"(?![A-Za-z]))", r"\\renewcommand\1", t)):
                    self.c.review.append(f"\\{name} is defined by a package and by the manuscript. The author's version is used.")
                    return f"\\{name} was already defined. The author's definition now replaces it."
                if d.file and (pkg := Path(d.file).stem) and self._edit_main(lambda t, p=pkg, n=name: re.sub(r"(\\usepackage(\[[^\]]*\])?\{" + re.escape(p) + r"\})", lambda q: f"\\let\\{n}\\relax\\let\\end{n}\\relax\n" + q[1], t, count=1)):
                    return f"\\{name} is defined by the class and by {pkg}. The version of {pkg} is used."
            elif x := re.search(r"Environment (\S+) undefined", m):
                key = "env:" + x[1]
                if key in tried:
                    continue
                tried.add(key)
                p = ENV_PROVIDERS.get(x[1])
                if p and f"{{{p}}}" not in read_text(self.c.main) and self._add_package(p):
                    return f"Package {p} added for the {x[1]} environment."
                if x[1] in THEOREM_TITLES and self._add_line(f"\\newtheorem{{{x[1]}}}{{{THEOREM_TITLES[x[1]]}}}"):
                    return f"Theorem environment {x[1]} defined."
                self.c.review.append(f"The environment {x[1]} is not known to the new class")
            elif x := re.search(r"Undefined control sequence:? \\([A-Za-z@]+)", m):
                key = "cmd:" + x[1]
                if key in tried:
                    continue
                tried.add(key)
                p = PROVIDERS.get(x[1])
                if p and f"{{{p}}}" not in read_text(self.c.main) and self._add_package(p):
                    return f"Package {p} added for \\{x[1]}."
                self.c.review.append(f"\\{x[1]} is not defined in the new class ({Path(d.file).name}:{d.line}). It probably came from {self.ms.cls}.")
            elif "already defined" not in m and (x := re.search(r"No counter '(\w+)' defined", m)):
                key = "ctr:" + x[1]
                if key not in tried:
                    tried.add(key)
                    if self._add_line(f"\\newcounter{{{x[1]}}}"):
                        return f"Counter {x[1]} defined."
            elif x := re.search(r"Unknown option [`'](\S+)' for (?:package|class) [`']?(\w+)", m):
                key = f"opt:{x[1]}:{x[2]}"
                if key in tried:
                    continue
                tried.add(key)
                if self._edit_main(lambda t, a=x[1], p=x[2]: re.sub(r"(\\(?:usepackage|documentclass)\[)([^\]]*)(\]\{" + p + r"\})", lambda q: q[1] + ",".join(o for o in q[2].split(",") if o.strip() != a) + q[3], t)):
                    return f"Option {x[1]} of {x[2]} removed (unknown)."
        if not r.errors and self.pr.columns == 2 and self.cx.on("floats"):
            return self._widen(proj, r, tried)
        return ""

    def _add_package(self, p: str) -> bool:
        def f(t: str) -> str:
            i = t.find("\\usepackage{hyperref}")
            a = i if i >= 0 else t.find("\\begin{document}")
            j = t.rfind("\\usepackage", 0, a) if i < 0 else -1
            if j >= 0:
                k = t.find("\n", j) + 1
                return t[:k] + f"\\usepackage{{{p}}}\n" + t[k:]
            k = t.find("\n", t.find("\\documentclass")) + 1 if i < 0 else i
            return t[:k] + f"\\usepackage{{{p}}}\n" + t[k:]

        return self._edit_main(f)

    def _widen(self, proj: Project, r: BuildResult, tried: set[str]) -> str:
        """Tables that stick out of a column by more than 5 pt span both columns."""
        for d in r.diagnostics:
            if d.code != "overfull" or d.data.get("points", 0) < 5 or not d.file or not d.line:
                continue
            p = Path(d.file)
            if not p.is_file() or not p.is_relative_to(proj.root):
                continue
            doc = proj.parsed(p)[0]
            for e in doc.envs("table", "figure"):
                a, b = doc.line_of(e.start), doc.line_of(e.end)
                key = f"wide:{p}:{e.start}"
                if a <= d.line <= b and key not in tried:
                    tried.add(key)
                    es = transforms.env_rename(e, e.name + "*")
                    if e.opt and re.fullmatch(r"[!hHb]+", e.opt[0].inner.strip()):
                        es.append(Edit(e.opt[0].inner_start, e.opt[0].inner_end, "t"))
                    write_text(p, apply(doc.text, es))
                    return f"A {e.name} in {p.name} (line {a}) was {d.data['points']:.0f} pt too wide for one column. It now spans both columns."
        wide = [d for d in r.diagnostics if d.code == "overfull" and d.data.get("points", 0) >= 5]
        for d in wide:
            msg = f"Content is {d.data['points']:.0f} pt wider than the column at {Path(d.file).name}:{d.line}. A long equation may need a line break."
            if msg not in self.c.review:
                self.c.review.append(msg)
        return ""


_KERNEL = set("""section subsection subsubsection paragraph subparagraph title author date maketitle thanks and caption label ref cite item footnote footnotemark footnotetext textbf textit emph
begin end centering small footnotesize scriptsize tiny large Large LARGE huge Huge normalsize appendix abstract bibliography bibliographystyle bibitem newblock today figurename tablename
refname abstractname appendixname contentsname listfigurename listtablename thesection thesubsection thesubsubsection thefigure thetable theequation thepage theenumi labelenumi labelitemi
tableofcontents listoffigures listoftables part chapter bf it rm sf tt sc sl em cal mit hline cline multicolumn pagestyle thispagestyle markboth markright clearpage newpage cleardoublepage
par noindent indent quad qquad hfill vfill hspace vspace smallskip medskip bigskip linewidth textwidth columnwidth arraystretch tabcolsep arraycolsep sloppy fussy ldots dots protect
frontmatter mainmatter backmatter topfraction bottomfraction textfraction floatpagefraction baselinestretch parindent parskip twocolumn onecolumn raggedright raggedleft url path left right
sum int prod frac sqrt bar hat vec dot ddot tilde quotation verse sbox mbox fbox makebox framebox parbox raisebox rule input include""".split())


def quick_convert(source: Path, template: Path, out: Path, dist: Distribution | None, **kw) -> Conversion:
    build = {k: kw.pop(k) for k in ("build", "compile_original", "make_zip") if k in kw}
    return Converter(source, template, dist, **kw).convert(out, **build)


def as_json(c: Conversion) -> str:
    return json.dumps(
        {
            "tool": f"{APP_NAME} {__version__}", "source_class": c.ms.cls, "target": c.profile.to_dict(), "plan": [i.__dict__ for i in c.plan.items], "actions": c.actions, "repairs": c.repairs,
            "review": c.review, "notes": c.notes, "extras": c.extras, "integrity": c.integrity.to_dict() if c.integrity else None, "source_unchanged": c.source_intact,
            "build": {"ok": c.build.ok, "engine": c.build.engine, "pages": c.build.pages, "errors": [d.message for d in c.build.errors]} if c.build else None,
        }, indent=1, ensure_ascii=False)


__all__ = ["IMAGE_EXTS", "Conversion", "Converter", "Plan", "PlanItem", "as_json", "quick_convert"]
