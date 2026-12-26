"""Installing, updating and rolling back TeX packages; finding conflicts."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..core import process
from ..core.diagnostics import Diagnostic, Severity
from ..latex.parser import Document
from ..latex.structure import split_keys
from .detect import Distribution

REPOSITORY = "https://mirror.ctan.org/systems/texlive/tlnet"

Line = Callable[[str], None]


@dataclass
class PackageInfo:
    name: str
    installed: bool
    revision: str = ""
    description: str = ""


class PackageError(RuntimeError):
    pass


_CORE = ("texlive.infra", "texlive.infra.windows", "tlperl.windows")


def repo_arg(folder: Path) -> str:
    """The --repository value for a folder.

    tlmgr splits it at spaces ("C:/Users/Ann Example/..."). It decodes %20 only when it
    gets several repositories with tags, so such a folder is named twice."""
    p = folder.as_posix()
    if " " not in p:
        return p
    p = p.replace("%", "%25").replace(" ", "%20")
    return f"{p}#main {p}#same"


class PackageManager:
    """Same interface for TeX Live (tlmgr) and MiKTeX (miktex)."""

    def __init__(self, dist: Distribution, repository: str = ""):
        from .index import Index

        self.d = dist
        self.ix = Index(repository or REPOSITORY)

    @property
    def can_rollback(self) -> bool:
        return self.d.kind == "texlive"

    @property
    def writable(self) -> bool:
        """A system TeX Live may need administrator rights."""
        import os

        return self.d.kind == "miktex" or os.access(self.d.root, os.W_OK)

    def _tl(self, *args: str, on_line: Line | None = None, token: process.CancelToken | None = None, timeout: float = 1800) -> process.Result:
        exe = self.d.tool("tlmgr")
        if not exe:
            raise PackageError("tlmgr was not found in this TeX Live")
        (self.d.root / "tlpkg/backups").mkdir(exist_ok=True)  # tlmgr stops if it is missing
        pre = ["--repository", repo_arg(self.ix.dir)] if args[0] in ("install", "update") else []
        return process.run([exe, *pre, *args], env=self.d.env(), on_line=on_line, token=token, timeout=timeout)

    def _mk(self, *args: str, on_line: Line | None = None, token: process.CancelToken | None = None, timeout: float = 1800) -> process.Result:
        exe = self.d.tool("miktex")
        if not exe:
            raise PackageError("The miktex command was not found")
        return process.run([exe, *args], env=self.d.env(), on_line=on_line, token=token, timeout=timeout)

    def provider_of(self, files: list[str]) -> dict[str, str]:
        """File name -> package that contains it."""
        out: dict[str, str] = {}
        for f in files:
            f = f.strip().split("/")[-1]
            if "." not in f:
                f += ".sty"
            if self.d.kind == "texlive":
                self.ix.refresh()
                if p := self.ix.provider(f):
                    out[f] = p
            else:
                stem = f.rsplit(".", 1)[0]
                r = self._mk("packages", "list", "--template", "{id}", timeout=120)
                ids = {x.strip().lower(): x.strip() for x in r.output.splitlines()}
                name = _MIKTEX_NAMES.get(stem.lower(), stem.lower())
                if name in ids:
                    out[f] = ids[name]
        return out

    def install(self, names: list[str], on_line: Line | None = None, token: process.CancelToken | None = None) -> list[str]:
        """Install packages with their dependencies. Returns what was installed."""
        names = [n for n in dict.fromkeys(names) if re.fullmatch(r"[\w.+-]+", n)]
        if not names:
            return []
        if self.d.kind == "texlive":
            say = on_line or (lambda s: None)
            self.ix.refresh(lambda m, f: say(m), token=token)
            known = [n for n in names if n in self.ix.db]
            need = [c.name for c in self.ix.missing(known, self._all())]
            if need:
                self._update_tlmgr(say, token)
                self.ix.fetch(need, lambda m, f: say(m), token)
                r = self._tl("install", "--no-depends", *need, on_line=on_line, token=token)
                self.d.invalidate()
                if r.cancelled:
                    raise InterruptedError("cancelled")
                if bad := [n for n in need if n not in self._all()]:
                    raise PackageError(f"{', '.join(bad)} could not be installed.\n{_tail(r.output)}")
                self.ix.clean()
            return known
        done = []
        for n in names:
            r = self._mk("packages", "install", n, on_line=on_line, token=token)
            if r.ok or "already installed" in r.output:
                done.append(n)
        self.d.invalidate()
        return done

    def install_for_files(self, files: list[str], on_line: Line | None = None, token: process.CancelToken | None = None) -> list[str]:
        pk = self.provider_of(files)
        return self.install(list(pk.values()), on_line, token) if pk else []

    def search(self, term: str) -> list[PackageInfo]:
        if self.d.kind == "texlive":
            self.ix.refresh()
            inst, t = self.installed(), term.lower()
            hits = [e for e in self.ix.db.values() if "." not in e.name and not e.name.startswith(("collection-", "scheme-", "hyphen-")) and (t in e.name.lower() or t in e.title.lower())]
            hits.sort(key=lambda e: (e.name.lower() != t, not e.name.lower().startswith(t), t not in e.name.lower(), e.name))
            return [PackageInfo(e.name, e.name in inst, inst.get(e.name, ""), e.title) for e in hits]
        r = self._mk("packages", "list", "--template", "{id}|{isInstalled}|{title}", timeout=120)
        out = []
        for ln in r.output.splitlines():
            a = ln.split("|", 2)
            if len(a) == 3 and term.lower() in ln.lower():
                out.append(PackageInfo(a[0], a[1] == "true", description=a[2]))
        return out

    def _all(self) -> set[str]:
        """Every installed package, with the ones for this platform."""
        try:
            return {ln[5:] for ln in (self.d.root / "tlpkg/texlive.tlpdb").read_text("utf-8", "replace").splitlines() if ln.startswith("name ")}
        except OSError:
            return set()

    def installed(self) -> dict[str, str]:
        """name -> revision, read from the local database (no network, no process)."""
        if self.d.kind == "texlive":
            db = self.d.root / "tlpkg/texlive.tlpdb"
            out, name = {}, ""
            try:
                for ln in db.read_text("utf-8", "replace").splitlines():
                    if ln.startswith("name "):
                        name = ln[5:]
                    elif ln.startswith("revision ") and "." not in name:
                        out[name] = ln[9:]
            except OSError:
                pass
            return out
        r = self._mk("packages", "list", "--template", "{id}|{isInstalled}|{version}", timeout=120)
        rows = [ln.split("|") for ln in r.output.splitlines() if ln.count("|") >= 2]
        return {a[0]: a[2] for a in rows if a[1] == "true"}

    def updates(self) -> list[tuple[str, str, str]]:
        """(name, installed, available)."""
        if self.d.kind == "texlive":
            self.ix.refresh(force=True)
            db = self.ix.db
            return [(n, rev, db[n].revision) for n, rev in sorted(self.installed().items()) if n in db and db[n].revision.isdigit() and rev.isdigit() and int(db[n].revision) > int(rev)]
        r = self._mk("packages", "check-update", timeout=300)
        return [(ln.strip(), "", "") for ln in r.output.splitlines() if re.fullmatch(r"\s*[\w.+-]+\s*", ln)]

    def update(self, names: list[str] | None = None, on_line: Line | None = None, token: process.CancelToken | None = None) -> None:
        if self.d.kind == "texlive":
            say = on_line or (lambda s: None)
            names = names or [n for n, _, _ in self.updates()]
            if not names:
                return
            self.ix.refresh(lambda m, f: say(m), token=token)
            if bad := [n for n in names if n not in self.ix.db]:
                raise PackageError(f"The package server does not know {', '.join(bad)}")
            have = self._all()
            need = [n for p in names for n in (p, f"{p}.windows") if n in have or n == p]
            need += [c.name for c in self.ix.missing(names, have) if c.name not in need]
            target = {n: self.ix.db[n].revision for n in names}
            now = self.installed()
            if not any(target[n].isdigit() and now.get(n, "0").isdigit() and int(target[n]) > int(now.get(n, "0")) for n in names):
                raise PackageError(f"The download server has no newer version of {', '.join(names)}")
            self._update_tlmgr(say, token)
            self.ix.fetch(need, lambda m, f: say(m), token)
            r = self._tl("update", "--backup", "--no-depends", *names, on_line=on_line, token=token)
            if new := [n for n in need if n not in have]:
                self._tl("install", "--no-depends", *new, on_line=on_line, token=token)
            self.ix.clean()
        else:
            r = self._mk("packages", "update", *(names or []), on_line=on_line, token=token)
        self.d.invalidate()
        if r.cancelled:
            raise InterruptedError("cancelled")
        if not r.ok:
            raise PackageError(_tail(r.output))
        if self.d.kind == "texlive":  # tlmgr can fail and still report success
            now = self.installed()
            if bad := [n for n, rev in target.items() if int(now.get(n, "0")) < int(rev)]:
                raise PackageError(f"{', '.join(bad)} could not be updated.\n{_tail(r.output)}")

    def _update_tlmgr(self, say: Line, token: process.CancelToken | None) -> None:
        """tlmgr refuses to update and to install anything while the server has a newer tlmgr."""
        old = lambda: [n for n, rev in self._revisions().items() if n in _CORE and n in self.ix.db and int(self.ix.db[n].revision) > int(rev)]
        core = old()
        if not core:
            return
        say("Updating the package manager of TeX Live first")
        self.ix.fetch(core, lambda m, f: say(m), token)
        r = self._tl("update", "--self", on_line=say, token=token)
        if r.cancelled:
            raise InterruptedError("cancelled")
        if left := old():
            raise PackageError(f"The package manager of TeX Live could not be updated ({', '.join(left)}).\n{_tail(r.output)}")

    def _revisions(self) -> dict[str, str]:
        """Every installed package, also the ones for Windows, with its revision."""
        out, name = {}, ""
        for ln in (self.d.root / "tlpkg/texlive.tlpdb").read_text("utf-8", "replace").splitlines():
            if ln.startswith("name "):
                name = ln[5:]
            elif ln.startswith("revision "):
                out[name] = ln[9:]
        return out

    def backups(self) -> dict[str, list[str]]:
        """Package -> older revisions that can be restored."""
        out: dict[str, list[str]] = {}
        d = self.d.root / "tlpkg/backups"
        for p in sorted(d.glob("*.tar.*")) if d.is_dir() else []:
            if m := re.match(r"(.+)\.r(\d+)\.tar\.\w+$", p.name):
                out.setdefault(m[1], []).append(m[2])
        return out

    def rollback(self, name: str, revision: str, on_line: Line | None = None) -> None:
        if not self.can_rollback:
            raise PackageError("MiKTeX cannot restore older package versions")
        if revision not in self.backups().get(name, []):
            raise PackageError(f"There is no saved version {revision} of {name}")
        r = self._tl("restore", "--force", name, revision, on_line=on_line)
        self.d.invalidate()
        if not r.ok or self.installed().get(name) != revision:
            raise PackageError(f"{name} could not be restored.\n{_tail(r.output)}")

    def remove(self, name: str, on_line: Line | None = None) -> None:
        r = self._tl("remove", name, on_line=on_line) if self.d.kind == "texlive" else self._mk("packages", "remove", name, on_line=on_line)
        self.d.invalidate()
        if not r.ok:
            raise PackageError(_tail(r.output))


def _tail(s: str) -> str:
    return "\n".join(s.strip().splitlines()[-6:])


_MIKTEX_NAMES = {
    "algorithm": "algorithms", "algpseudocode": "algorithmicx", "algorithmic": "algorithms", "amsmath": "amsmath", "cas-sc": "els-cas-templates",
    "cas-dc": "els-cas-templates", "elsarticle-num": "elsarticle", "ieeetran": "ieeetran", "tabularx": "tools", "longtable": "tools",
    "tikz": "pgf", "balance": "preprint", "stfloats": "sttools", "flushend": "sttools", "revtex4-2": "revtex", "authblk": "preprint",
    "subcaption": "caption", "ieeetrantools": "ieeetran",
}

# -- conflicts ---------------------------------------------------------------
# (a, b, explanation, severity)
CONFLICTS = [
    ("subfig", "subcaption", "subfig and subcaption define the same commands. Keep one of them.", "error"),
    ("subfigure", "subcaption", "subfigure is obsolete and clashes with subcaption. Remove subfigure.", "error"),
    ("subfigure", "subfig", "subfigure is obsolete and clashes with subfig. Remove subfigure.", "error"),
    ("natbib", "biblatex", "natbib and biblatex cannot be loaded together. Use the natbib=true option of biblatex.", "error"),
    ("cite", "natbib", "cite and natbib both redefine \\cite. Use natbib with sort&compress.", "error"),
    ("cite", "biblatex", "cite and biblatex cannot be loaded together.", "error"),
    ("algorithmic", "algpseudocode", "algorithmic and algpseudocode define the same commands. Keep one of them.", "error"),
    ("algorithm2e", "algorithm", "algorithm2e and algorithm both define the algorithm environment. Load algorithm2e with [algo2e], or keep one.", "error"),
    ("algorithm2e", "algpseudocode", "algorithm2e clashes with algpseudocode.", "warning"),
    ("ulem", "soul", "Both change underlining. Load ulem with [normalem] so that \\emph stays italic.", "info"),
    ("epsfig", "graphicx", "epsfig is obsolete. graphicx is enough.", "info"),
    ("times", "newtxtext", "Two text fonts are selected. The last one wins.", "warning"),
    ("fontspec", "inputenc", "inputenc is not used with XeLaTeX or LuaLaTeX.", "warning"),
    ("txfonts", "amssymb", "txfonts redefines amssymb symbols. Load txfonts last, or use newtxmath.", "warning"),
    ("caption", "IEEEtran!", "The caption package changes IEEE caption style. Use subfig with caption=false.", "warning"),
]
# a must be loaded after b
ORDER = [("cleveref", "hyperref"), ("cleveref", "amsmath"), ("hyperref", "natbib"), ("glossaries", "hyperref"), ("algorithm", "hyperref"),
         ("hypcap", "hyperref"), ("cleveref", "varioref")]
OBSOLETE_PACKAGES = {
    "subfigure": "subcaption", "epsfig": "graphicx", "times": "newtxtext and newtxmath", "mathptmx": "newtxtext and newtxmath",
    "a4wide": "geometry", "caption2": "caption", "fancyheadings": "fancyhdr", "doublespace": "setspace", "SIunits": "siunitx",
    "siunits": "siunitx", "t1enc": "fontenc with T1", "isolatin1": "inputenc", "here": "float", "glossary": "glossaries", "psfig": "graphicx",
    "utf8x": "inputenc with utf8", "palatino": "newpxtext",
}
OBSOLETE_COMMANDS = {
    "bf": r"\textbf{...} or \bfseries", "it": r"\textit{...} or \itshape", "rm": r"\textrm{...} or \rmfamily", "tt": r"\texttt{...} or \ttfamily",
    "sc": r"\textsc{...} or \scshape", "sf": r"\textsf{...} or \sffamily", "sl": r"\textsl{...} or \slshape", "over": r"\frac{..}{..}",
    "centerline": r"\centering", "psfig": r"\includegraphics", "epsfig": r"\includegraphics", "atop": r"\genfrac", "choose": r"\binom",
}
OBSOLETE_ENVS = {"eqnarray": "align", "eqnarray*": "align*", "displaymath": r"\[ ... \]"}


def loaded(doc: Document) -> list[tuple[str, list[str], int]]:
    out = []
    for m in doc.macros("usepackage", "RequirePackage"):
        if m.mand:
            opts = split_keys(m.opt[0].inner) if m.opt and m.opt[0].start < m.mand[0].start else []
            out += [(k, opts, m.start) for k in split_keys(m.arg())]
    return out


def check(doc: Document, file: str = "") -> list[Diagnostic]:
    """Conflicts, double loading, load order, obsolete packages and commands."""
    S = Severity
    out: list[Diagnostic] = []
    add = lambda sev, msg, pos, code, hint="", **d: out.append(Diagnostic(sev, msg, file, doc.line_of(pos), code, "lint", hint, {"pos": pos, **d}))
    pk = loaded(doc)
    pos = {}
    for name, opts, at in pk:
        if name in pos:
            first = next(o for n, o, _ in pk if n == name)
            clash = set(opts) - set(first)
            add(S.ERROR if clash else S.INFO, f"Package {name} is loaded twice" + (f" with different options ({', '.join(sorted(clash))})" if clash else ""),
                at, "option-clash" if clash else "double-package", "Keep one \\usepackage line with all options.", package=name)
        pos.setdefault(name, at)
    cls = doc.macro("documentclass")
    cname = cls.arg().strip() if cls else ""
    for a, b, why, sev in CONFLICTS:
        if a in pos and (b in pos or b == cname + "!"):
            if a == "caption" and any(n == "caption" and "caption=false" in o for n, o, _ in pk):
                continue
            add(S(sev), why, max(pos[a], pos.get(b, 0)), "package-conflict", a=a, b=b)
    for after, before in ORDER:
        if after in pos and before in pos and pos[after] < pos[before]:
            add(S.WARNING, f"Load {after} after {before}", pos[after], "package-order")
    for n, at in pos.items():
        if n in OBSOLETE_PACKAGES:
            add(S.INFO, f"Package {n} is obsolete. Use {OBSOLETE_PACKAGES[n]}.", at, "obsolete-package", package=n)
    for m in doc.macros(*OBSOLETE_COMMANDS):
        if m.name not in doc.defs:
            add(S.INFO, f"\\{m.name} is obsolete. Use {OBSOLETE_COMMANDS[m.name]}.", m.start, "obsolete-command", name=m.name)
    for e in doc.envs(*OBSOLETE_ENVS):
        if doc.text.startswith("\\begin", e.start):
            add(S.INFO, f"The {e.name} environment is obsolete. Use {OBSOLETE_ENVS[e.name]}.", e.start, "obsolete-env", name=e.name)
    return out


def lock(dist: Distribution, proj_packages: list[str]) -> dict[str, str]:
    """Revisions of the packages a project uses, stored in its settings."""
    inst = PackageManager(dist).installed()
    return {p: inst[p] for p in proj_packages if p in inst}


def version_changes(dist: Distribution, recorded: dict[str, str]) -> dict[str, str]:
    """Packages whose version is not the recorded one, for example on another computer or after an update."""
    try:
        inst = PackageManager(dist).installed()
    except (OSError, RuntimeError):
        return {}
    return {p: inst.get(p, "not installed") for p, v in recorded.items() if inst.get(p) != v}


def disk_ok(path: Path, need_mb: int) -> bool:
    return shutil.disk_usage(path).free > need_mb << 20
