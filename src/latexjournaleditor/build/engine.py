"""Builds a project: engine choice, passes, bibliography, index, caching."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..core import process
from ..core.diagnostics import Diagnostic, Severity
from ..core.fsutil import read_text
from ..core.process import CancelToken
from ..project.model import BUILD, Project
from ..texenv.detect import Distribution
from .logparse import LogReport, parse_bibtex, parse_log

_MAGIC = re.compile(r"^%\s*!\s*TeX\s+(?:TS-)?program\s*=\s*(\w+)", re.I | re.M)
_XE = {"fontspec", "unicode-math", "polyglossia", "xeCJK", "mathspec", "xltxtra", "xunicode", "ctex"}
_LUA = {"luacode", "luatexja", "luamplib", "luacolor", "luatextra"}
ENGINES = ("pdflatex", "xelatex", "lualatex")


def detect_engine(proj: Project) -> tuple[str, str]:
    """(engine, reason)."""
    if proj.config.engine in ENGINES:
        return proj.config.engine, "chosen in the project settings"
    if not proj.main:
        return "pdflatex", "default"
    text = proj.text(proj.main)
    if (m := _MAGIC.search(text[:3000])) and m[1].lower() in ENGINES:
        return m[1].lower(), "set by the % !TeX program line"
    pkgs = {n for p in proj.tex_files() for n, _, _ in proj.parsed(p)[1].packages}
    if hit := pkgs & _LUA or ({"\\directlua"} if "\\directlua" in text else set()):
        return "lualatex", f"needed by {sorted(hit)[0]}"
    if hit := pkgs & _XE:
        return "xelatex", f"needed by {sorted(hit)[0]}"
    if "pstricks" in pkgs or any(p.startswith("pst-") for p in pkgs):
        return "xelatex", "needed by pstricks"
    return "pdflatex", "default"


@dataclass
class BuildResult:
    ok: bool
    pdf: Path | None
    engine: str
    engine_reason: str
    diagnostics: list[Diagnostic] = field(default_factory=list)
    log: str = ""
    seconds: float = 0.0
    passes: int = 0
    pages: int = 0
    cached: bool = False
    cancelled: bool = False
    timed_out: bool = False
    installed: list[str] = field(default_factory=list)
    report: LogReport | None = None
    steps: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == Severity.ERROR]


class Builder:
    """One instance per project. ``build`` is synchronous; the UI calls it from a thread."""

    def __init__(self, proj: Project, dist: Distribution, *, timeout: float = 240, max_passes: int = 5, memory_mb: int = 4096,
                 on_line: Callable[[str], None] | None = None,
                 on_missing: Callable[[list[str]], list[str]] | None = None, token: CancelToken | None = None):
        self.p, self.dist = proj, dist
        self.timeout, self.max_passes, self.memory = timeout, max_passes, memory_mb
        self.line = on_line or (lambda s: None)
        self.on_missing = on_missing  # gets missing file names, returns the packages it installed
        self.token = token or CancelToken()

    # -- commands ----------------------------------------------------------
    @property
    def shell_escape(self) -> bool:
        return self.p.config.trusted and self.p.config.shell_escape

    def env(self) -> dict[str, str]:
        out, main = self.p.build_dir, self.p.main.parent
        sep = os.pathsep
        extra = {
            "max_print_line": "10000", "error_line": "254", "half_error_line": "238",
            "TEXINPUTS": sep.join([".", str(out), ""]),
            "BIBINPUTS": sep.join([".", str(main), str(self.p.root), ""]),
            "BSTINPUTS": sep.join([".", str(main), str(self.p.root), ""]),
        }
        if not self.p.config.trusted:
            extra |= {"openin_any": "p", "openout_any": "p", "shell_escape": "f"}
            # Paranoid mode only allows the current tree, so keep search paths relative.
            rel = os.path.relpath(out, main).replace("\\", "/")
            extra["TEXINPUTS"] = sep.join([".", "./" + rel, ""])
        return self.dist.env(extra)

    def tex_args(self, engine: str) -> list[str]:
        exe = self.dist.tool(engine)
        if not exe:
            raise RuntimeError(f"{engine} is not part of {self.dist.name}")
        a = [str(exe), "-interaction=nonstopmode", "-file-line-error", "-synctex=1", "-recorder", f"-output-directory={BUILD}"]
        if self.dist.kind == "miktex":
            a += ["--disable-installer", "--max-print-line=10000", "--enable-write18" if self.shell_escape else "--disable-write18"]
        else:
            a.append("-shell-escape" if self.shell_escape else "-no-shell-escape")
        if self.p.config.trusted:
            a += self.p.config.extra_args
        return [*a, self.p.main.name]

    def _run(self, args: list, cwd: Path, limit: float) -> process.Result:
        return process.run(args, cwd=cwd, env=self.env(), timeout=max(limit, 1), token=self.token, on_line=self.line,
                           memory_mb=self.memory, max_processes=0 if self.shell_escape else 16)

    # -- caching -----------------------------------------------------------
    def _state_file(self) -> Path:
        return self.p.build_dir / f"{self.p.main.stem}.galley.json"

    def _inputs(self) -> list[Path]:
        """Project files the last run read, from TeX's own recorder."""
        fls = self.p.build_dir / f"{self.p.main.stem}.fls"
        out: set[Path] = set(self.p.bib_files())
        base = self.p.main.parent
        try:
            for ln in fls.read_text("utf-8", "replace").splitlines():
                if ln.startswith("INPUT "):
                    p = Path(ln[6:].strip())
                    p = (p if p.is_absolute() else base / p).resolve()
                    if p.is_relative_to(self.p.root) and self.p.build_dir.resolve() not in p.parents:
                        out.add(p)
        except OSError:
            pass
        return sorted(out)

    @staticmethod
    def _hash(files: list[Path]) -> str:
        h = hashlib.sha256()
        for f in files:
            h.update(str(f).encode())
            try:
                h.update(f.read_bytes())
            except OSError:
                h.update(b"missing")
        return h.hexdigest()

    def up_to_date(self, engine: str) -> bool:
        try:
            st = json.loads(self._state_file().read_text())
        except (OSError, ValueError):
            return False
        files = [Path(x) for x in st.get("files", [])]
        return bool(
            st.get("ok") and st.get("args") == self.tex_args(engine) and self.p.pdf.is_file()
            and files and st.get("hash") == self._hash(files)
        )

    def _aux_hash(self) -> str:
        d = self.p.build_dir
        exts = (".aux", ".toc", ".lof", ".lot", ".out", ".bbl", ".gls", ".acr", ".ind", ".brf", ".loa", ".spl")
        return self._hash(sorted(p for p in d.rglob("*") if p.suffix in exts))

    # -- helpers -----------------------------------------------------------
    def _prepare(self) -> None:
        out = self.p.build_dir
        out.mkdir(exist_ok=True)
        # \include writes sub/file.aux, so the folders must exist.
        for f in self.p.tex_files():
            try:
                (out / f.parent.relative_to(self.p.main.parent)).mkdir(parents=True, exist_ok=True)
            except ValueError:
                pass

    def _convert_eps(self, engine: str, steps: list[str]) -> None:
        """EPS to PDF without giving TeX shell access. The original is not touched."""
        if engine == "xelatex":
            return
        tool = self.dist.tool("epstopdf")
        for d in self.p.deps():
            if d.kind != "image" or not d.path or d.path.suffix.lower() != ".eps":
                continue
            try:
                rel = d.path.relative_to(self.p.main.parent)
            except ValueError:
                continue
            target = self.p.build_dir / rel.parent / f"{rel.stem}-eps-converted-to.pdf"
            if target.is_file() and target.stat().st_mtime >= d.path.stat().st_mtime:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if tool:
                r = self._run([tool, f"--outfile={target}", d.path], self.p.main.parent, 60)
                steps.append(f"epstopdf {rel}: {'ok' if r.ok else 'failed'}")

    def missing_packages(self) -> list[str]:
        """Classes, packages and styles the source names that are not installed."""
        miss = []
        local = {p.name.lower() for p in self.p.files()}
        for f in self.p.tex_files():
            doc, fa = self.p.parsed(f)
            want = [n + ".sty" for n, _, _ in fa.packages]
            if m := doc.macro("documentclass"):
                want.append(m.arg().strip() + ".cls")
            if m := doc.macro("bibliographystyle"):
                want.append(m.arg().strip() + ".bst")
            for w in want:
                if "#" in w or "\\" in w or "/" in w or w.lower() in local or w in miss:
                    continue
                if not self.dist.find(w):
                    miss.append(w)
        return miss

    def _bib_job(self) -> tuple[str, Path] | None:
        out, stem = self.p.build_dir, self.p.main.stem
        if self.p.config.bib == "none":
            return None
        if (out / f"{stem}.bcf").is_file() and self.p.config.bib != "bibtex":
            return "biber", out / f"{stem}.bcf"
        aux = out / f"{stem}.aux"
        if aux.is_file() and "\\bibdata" in aux.read_text("utf-8", "replace"):
            return "bibtex", aux
        return None

    def _bib_key(self, job: tuple[str, Path]) -> str:
        tool, f = job
        if tool == "biber":
            body = f.read_bytes()
        else:
            body = b""
            for a in sorted(self.p.build_dir.rglob("*.aux")):
                body += "\n".join(ln for ln in a.read_text("utf-8", "replace").splitlines() if ln.startswith(("\\citation", "\\bib"))).encode()
        styles = [p for p in self.p.files() if p.suffix.lower() in (".bst", ".bib")]
        return hashlib.sha256(body).hexdigest() + self._hash(styles)

    def _index_jobs(self) -> list[list[str]]:
        out, stem = self.p.build_dir, self.p.main.stem
        jobs = []
        idx = out / f"{stem}.idx"
        if idx.is_file() and idx.stat().st_size:
            jobs.append(["makeindex", "-q", idx.name])
        aux = out / f"{stem}.aux"
        if aux.is_file() and (out / f"{stem}.ist").is_file():
            for m in re.finditer(r"\\@newglossary\{[^}]*\}\{(\w+)\}\{(\w+)\}\{(\w+)\}", aux.read_text("utf-8", "replace")):
                log, gls, glo = m.groups()
                src = out / f"{stem}.{glo}"
                if src.is_file() and src.stat().st_size:
                    jobs.append(["makeindex", "-q", "-s", f"{stem}.ist", "-t", f"{stem}.{log}", "-o", f"{stem}.{gls}", src.name])
        return jobs

    # -- main --------------------------------------------------------------
    def build(self, force: bool = False) -> BuildResult:
        t0 = time.monotonic()
        if not self.p.main:
            return BuildResult(False, None, "", "", [Diagnostic(Severity.ERROR, "This project has no main .tex file", source="build")])
        engine, why = detect_engine(self.p)
        res = BuildResult(False, None, engine, why)
        try:
            args = self.tex_args(engine)
        except RuntimeError as e:
            res.diagnostics.append(Diagnostic(Severity.ERROR, str(e), source="build"))
            return res
        if not force and self.up_to_date(engine):
            log = self.p.build_dir / f"{self.p.main.stem}.log"
            res.report = parse_log(log.read_text("utf-8", "replace"), self.p.main.parent)
            res.diagnostics, res.pages = self._clean(res.report.diagnostics), res.report.pages
            res.ok, res.pdf, res.cached = True, self.p.pdf, True
            res.log = "Nothing changed since the last build."
            self.line(res.log)
            return res
        self._prepare()
        if self.on_missing and (miss := self.missing_packages()):
            self._install(miss, res)
        self._convert_eps(engine, res.steps)
        if self.p.config.use_latexmk:
            return self._latexmk(engine, res, t0)

        cwd, out = self.p.main.parent, self.p.build_dir
        left = lambda: self.timeout - (time.monotonic() - t0)
        bib_diags: list[Diagnostic] = []
        bib_key = self._load_bib_key()
        installs, extra_after_bib = 0, 0
        prev = self._aux_hash()
        logtext = ""
        while res.passes < self.max_passes + installs:
            res.passes += 1
            self.line(f"--- {engine}, pass {res.passes}")
            r = self._run(args, cwd, left())
            res.steps.append(f"{engine} pass {res.passes}: exit {r.code}, {r.seconds:.1f} s")
            res.cancelled, res.timed_out = r.cancelled, r.timed_out
            if r.cancelled or r.timed_out:
                break
            logf = out / f"{self.p.main.stem}.log"
            logtext = logf.read_text("utf-8", "replace") if logf.is_file() else r.output
            res.report = parse_log(logtext, cwd)
            missing = res.report.missing_files
            if missing and self.on_missing and installs < 12 and self._install(missing, res):
                installs += 1
                continue
            if "Fatal error" in logtext or "Emergency stop" in logtext or r.code == 127:
                break
            ran = False
            if (job := self._bib_job()) and (key := self._bib_key(job)) != bib_key:
                bib_key, ran = key, True
                tool = self.dist.tool(job[0])
                if not tool:
                    bib_diags = [Diagnostic(Severity.ERROR, f"{job[0]} is not installed", source="build")]
                else:
                    self.line(f"--- {job[0]}")
                    br = self._run([tool, self.p.main.stem], out, left())
                    res.steps.append(f"{job[0]}: exit {br.code}, {br.seconds:.1f} s")
                    res.cancelled, res.timed_out = br.cancelled, br.timed_out
                    if br.cancelled or br.timed_out:
                        break
                    bib_diags = parse_bibtex(br.output, cwd)
                    if br.code and not any(d.severity == Severity.ERROR for d in bib_diags):
                        bib_diags.append(Diagnostic(Severity.ERROR, f"{job[0]} failed: {br.output.strip()[-300:]}", source="build"))
                    self._save_bib(key, bib_diags)
            if not ran and not bib_diags and bib_key:
                bib_diags = self._load_bib_diags()
            for ij in self._index_jobs():
                src = out / ij[-1]
                h = self._hash([src])
                mark = out / (src.name + ".sha")
                if not mark.is_file() or mark.read_text() != h:
                    if t := self.dist.tool(ij[0]):
                        self._run([t, *ij[1:]], out, left())
                        mark.write_text(h)
                        ran = True
            now = self._aux_hash()
            if not ran and now == prev and not (res.report.rerun and res.passes < 3 + extra_after_bib):
                break
            prev = now
        res.log = logtext
        pdf = self.p.pdf
        res.seconds = time.monotonic() - t0
        if res.report:
            res.diagnostics = self._clean(res.report.diagnostics) + bib_diags
            res.pages = res.report.pages
        if res.timed_out:
            res.diagnostics.insert(0, Diagnostic(Severity.ERROR, f"The build was stopped after {self.timeout:.0f} seconds", source="build",
                                                 hint="Look for an endless loop in a macro, or raise the time limit in Settings."))
        elif res.report is None and not res.cancelled:
            res.diagnostics.append(Diagnostic(Severity.ERROR, "TeX did not run", source="build", hint=logtext[-500:]))
        res.pdf = pdf if pdf.is_file() and res.pages else None
        res.ok = bool(res.pdf) and not res.errors and not res.cancelled and not res.timed_out
        self._save_state(engine, res.ok)
        return res

    def _clean(self, ds: list[Diagnostic]) -> list[Diagnostic]:
        return sorted(ds, key=lambda d: d.severity.rank)

    def _install(self, files: list[str], res: BuildResult) -> bool:
        if self.token and self.token.cancelled:
            return False
        got = self.on_missing(files) if self.on_missing else []
        if got:
            res.installed += got
            self.dist.invalidate()
        return bool(got)

    def _load_bib_key(self) -> str:
        try:
            return json.loads((self.p.build_dir / "bib.galley.json").read_text("utf-8"))["key"] if (
                self.p.build_dir / f"{self.p.main.stem}.bbl").is_file() else ""
        except (OSError, ValueError, KeyError):
            return ""

    def _load_bib_diags(self) -> list[Diagnostic]:
        try:
            ds = json.loads((self.p.build_dir / "bib.galley.json").read_text("utf-8"))["diags"]
            return [Diagnostic(**{**d, "severity": Severity(d["severity"])}) for d in ds]
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def _save_bib(self, key: str, diags: list[Diagnostic]) -> None:
        (self.p.build_dir / "bib.galley.json").write_text(json.dumps({"key": key, "diags": [d.to_dict() for d in diags]}), "utf-8")

    def _save_state(self, engine: str, ok: bool) -> None:
        files = self._inputs()
        st = {"ok": ok, "args": self.tex_args(engine), "files": [str(f) for f in files], "hash": self._hash(files)}
        self._state_file().write_text(json.dumps(st))

    def _latexmk(self, engine: str, res: BuildResult, t0: float) -> BuildResult:
        exe = self.dist.tool("latexmk")
        if not exe:
            res.diagnostics.append(Diagnostic(Severity.ERROR, "latexmk is not installed", source="build"))
            return res
        flag = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}[engine]
        a = [exe, flag, "-interaction=nonstopmode", "-file-line-error", "-synctex=1", f"-outdir={BUILD}"]
        if not self.p.config.trusted:
            a.append("-norc")  # a latexmkrc file is a Perl program
        r = self._run([*a, "-latexoption=" + ("-shell-escape" if self.shell_escape else "-no-shell-escape"), self.p.main.name],
                      self.p.main.parent, self.timeout)
        logf = self.p.build_dir / f"{self.p.main.stem}.log"
        res.log = logf.read_text("utf-8", "replace") if logf.is_file() else r.output
        res.report = parse_log(res.log, self.p.main.parent)
        res.diagnostics, res.pages, res.passes = self._clean(res.report.diagnostics), res.report.pages, 1
        res.cancelled, res.timed_out, res.seconds = r.cancelled, r.timed_out, time.monotonic() - t0
        if not logf.is_file():
            res.diagnostics.append(Diagnostic(Severity.ERROR, "latexmk failed: " + r.output[-400:], source="build"))
        res.pdf = self.p.pdf if self.p.pdf.is_file() else None
        res.ok = bool(res.pdf) and not res.errors and r.ok
        return res


def clean(proj: Project) -> int:
    """Delete the build folder. It only ever holds generated files."""
    import shutil

    d = proj.build_dir
    if not d.is_dir():
        return 0
    n = sum(1 for p in d.rglob("*") if p.is_file())
    shutil.rmtree(d, ignore_errors=True)
    return n


def read_log(proj: Project) -> str:
    p = proj.build_dir / f"{proj.main.stem}.log"
    return read_text(p) if p.is_file() else ""
