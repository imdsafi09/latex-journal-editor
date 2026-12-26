"""Finding a usable TeX distribution."""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..core import paths, process

EXE = ".exe" if sys.platform == "win32" else ""
TOOLS = ["pdflatex", "xelatex", "lualatex", "bibtex", "biber", "latexmk", "makeindex", "makeglossaries", "synctex", "kpsewhich"]


@dataclass
class Distribution:
    kind: str  # "texlive" | "miktex"
    bindir: Path
    private: bool = False
    version: str = ""
    _found: dict[str, str | None] = field(default_factory=dict, repr=False)
    _ls: dict[str, str] | None = field(default=None, repr=False)

    @property
    def root(self) -> Path:
        return self.bindir.parents[1] if self.kind == "texlive" else self.bindir

    @property
    def name(self) -> str:
        label = "TeX Live" if self.kind == "texlive" else "MiKTeX"
        return f"{label} {self.version}".strip() + (" (built in)" if self.private else "")

    def tool(self, name: str) -> Path | None:
        for ext in (EXE, ".bat", ".cmd", "") if EXE else ("",):
            p = self.bindir / f"{name}{ext}"
            if p.is_file():
                return p
        return None

    def tools(self) -> dict[str, bool]:
        return {t: self.tool(t) is not None for t in TOOLS}

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        parts = [str(self.bindir)]
        if self.kind == "texlive" and sys.platform == "win32":
            for sub in ("tlpkg/tlperl/bin", "tlpkg/tlgs/bin"):
                if (d := self.root / sub).is_dir():
                    parts.append(str(d))
            # A PERL5LIB of another Perl breaks the bundled one.
            env.pop("PERL5LIB", None)
            env["TEXMFHOME"] = str(paths.data_dir() / "texmf-local") if self.private else env.get("TEXMFHOME", "~/texmf")
        env["PATH"] = os.pathsep.join([*parts, env.get("PATH", "")])
        env.update(extra or {})
        return env

    # -- file lookup -----------------------------------------------------
    def _index(self) -> dict[str, str]:
        """File name -> path, read from ls-R (TeX Live only). Fast and offline."""
        if self._ls is None:
            idx: dict[str, str] = {}
            if self.kind == "texlive":
                trees = [self.root / "texmf-dist", self.root / "texmf-var", self.root.parent / "texmf-local"]
                for tree in trees:
                    lsr = tree / "ls-R"
                    if not lsr.is_file():
                        continue
                    cur = ""
                    for line in lsr.read_text("utf-8", "replace").splitlines():
                        if line.startswith("./") and line.endswith(":"):
                            cur = line[2:-1]
                        elif line and not line.startswith("%") and "." in line:
                            if cur.startswith(("tex/", "bibtex/", "fonts/", "makeindex/")):
                                idx.setdefault(line, f"{tree}/{cur}/{line}")
            self._ls = idx
        return self._ls

    def invalidate(self) -> None:
        self._ls = None
        self._found.clear()

    def find(self, filename: str) -> Path | None:
        """Path of an installed TeX input file, or None. Never installs anything."""
        if filename in self._found:
            v = self._found[filename]
            return Path(v) if v else None
        hit = None
        if self.kind == "texlive":
            hit = self._index().get(filename)
        elif k := self.tool("kpsewhich"):
            # Without --miktex-disable-installer this call can open a download dialog.
            r = process.run([k, "--miktex-disable-installer", filename], timeout=20, env=self.env())
            out = [ln for ln in r.output.splitlines() if ln.strip() and Path(ln.strip()).is_file()]
            hit = out[0].strip() if out else None
        self._found[filename] = hit
        return Path(hit) if hit else None

    def has_package(self, name: str) -> bool:
        return self.find(f"{name}.sty") is not None

    def has_class(self, name: str) -> bool:
        return self.find(f"{name}.cls") is not None


def _bindir_in(root: Path) -> Path | None:
    """root/bin/windows, root/current/bin/windows or root/<year>/bin/windows."""
    for base in [root, root / "current", *sorted(root.glob("20[0-9][0-9]"), reverse=True)]:
        for d in sorted((base / "bin").glob("*")) if (base / "bin").is_dir() else []:
            if (d / f"pdftex{EXE}").is_file() or (d / f"pdflatex{EXE}").is_file():
                return d
    return None


def private() -> Distribution | None:
    root = paths.private_texlive()
    if (root / ".installing").exists():
        return None
    d = _bindir_in(root)
    if d:
        settle(d.parents[1])
    return Distribution("texlive", d, True, _tl_version(d)) if d else None


def settle(top: Path) -> bool:
    """Two files of TeX Live hold absolute paths. Correct them when the folder was moved or copied. True if changed."""
    done = False
    here = top.as_posix()
    try:
        f = top / "texmf-var/fonts/conf/fonts.conf"
        t = f.read_text("utf-8")
        n = re.sub(r"<dir>[^<]*?(/texmf-dist/fonts/(?:opentype|truetype))</dir>", lambda m: f"<dir>{here}{m[1]}</dir>", t)
        if n != t:
            f.write_text(n, "utf-8", newline="\n")
            done = True
    except OSError:
        pass
    try:
        f = top / "texmf.cnf"
        t = f.read_text("utf-8")
        n = re.sub(r"^(TEXMFHOME|TEXMFVAR|TEXMFCONFIG|TEXMFLOCAL)\s*=\s*[A-Za-z]:/.*/([\w-]+)$", r"\1 = $SELFAUTOPARENT/../\2", t, flags=re.M)
        if n != t:
            f.write_text(n, "utf-8", newline="\n")
            done = True
    except OSError:
        pass
    return done


def _tl_version(bindir: Path) -> str:
    rel = bindir.parents[1] / "release-texlive.txt"
    try:
        return next((w for w in rel.read_text("utf-8", "replace").split() if w.isdigit() and len(w) == 4), "")
    except OSError:
        return ""


def system() -> list[Distribution]:
    out: list[Distribution] = []
    if os.environ.get("LJE_NO_SYSTEM_TEX"):  # tests must not touch the user's own installation
        return out
    if hit := shutil.which("pdflatex"):
        b = Path(hit).resolve().parent if sys.platform != "win32" else Path(hit).parent
        if (b / f"miktex{EXE}").is_file() or "miktex" in str(b).lower():
            out.append(Distribution("miktex", b))
        else:
            out.append(Distribution("texlive", b, version=_tl_version(b)))
    if sys.platform == "win32":
        for base in (os.environ.get("LOCALAPPDATA", "") + r"\Programs\MiKTeX", r"C:\Program Files\MiKTeX"):
            b = Path(base) / "miktex/bin/x64"
            if (b / "pdflatex.exe").is_file() and all(b != d.bindir for d in out):
                out.append(Distribution("miktex", b))
        for drive in "CDE":
            r = Path(f"{drive}:/texlive")
            if r.is_dir() and (b := _bindir_in(r)) and all(b != d.bindir for d in out):
                out.append(Distribution("texlive", b, version=_tl_version(b)))
    return out


def detect(prefer: str = "auto") -> Distribution | None:
    """``prefer``: auto (built-in first), private, system, or a bin directory."""
    if prefer not in ("auto", "private", "system") and prefer:
        b = Path(prefer)
        if (b / f"pdflatex{EXE}").is_file():
            return Distribution("miktex" if (b / f"miktex{EXE}").is_file() else "texlive", b, version=_tl_version(b))
    if prefer != "system" and (d := private()):
        return d
    if prefer != "private" and (s := system()):
        return s[0]
    return None
