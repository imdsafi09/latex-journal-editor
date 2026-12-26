"""A LaTeX project on disk: main file, input files, images, bibliographies."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..core import paths
from ..core.fsutil import read_text, write_atomic
from ..latex.parser import Document, parse, parse_body
from ..latex.structure import Facts, facts

META = ".galley"
BUILD = "_build"
IGNORED_DIRS = {META, BUILD, ".git", "__pycache__", "node_modules", "__MACOSX", ".venv"}
IMAGE_EXTS = [".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".ps", ".mps"]
TEXT_EXTS = {".tex", ".bib", ".cls", ".sty", ".bst", ".bbx", ".cbx", ".def", ".cfg", ".clo", ".txt", ".md", ".csv", ".tikz", ".ltx", ".bbl", ".dat"}
ARTIFACTS = {
    ".aux", ".log", ".out", ".toc", ".lof", ".lot", ".blg", ".bcf", ".fls", ".fdb_latexmk", ".synctex.gz", ".synctex", ".run.xml",
    ".spl", ".nav", ".snm", ".vrb", ".idx", ".ilg", ".ind", ".glo", ".gls", ".glg", ".ist", ".acn", ".acr", ".alg", ".xdv", ".dvi",
    ".thm", ".loa", ".auxlock", ".brf", ".lbl",
}
_MAIN_NAMES = {"main": 5, "manuscript": 5, "paper": 4, "article": 3, "root": 3, "ms": 3, "index": 1}
_DOCCLASS = re.compile(r"^[^%\n]*\\documentclass", re.M)
_BEGINDOC = re.compile(r"^[^%\n]*\\begin\s*\{document\}", re.M)


def strip_ext(name: str, ext: str) -> str:
    return name[: -len(ext)] if name.lower().endswith(ext) else name


@dataclass
class Dep:
    kind: str  # tex, image, bib, style, class, other
    ref: str  # as written
    path: Path | None  # resolved, None = missing
    file: Path  # where it is used
    pos: int


@dataclass
class ProjectConfig:
    main: str = ""
    engine: str = "auto"  # auto, pdflatex, xelatex, lualatex
    bib: str = "auto"  # auto, bibtex, biber, none
    trusted: bool = False
    shell_escape: bool = False
    use_latexmk: bool = False
    extra_args: list[str] = field(default_factory=list)
    journal: str = ""  # template id for the compliance checker
    ai_consent: bool = False
    pinned_packages: dict[str, str] = field(default_factory=dict)
    limits: dict[str, int] = field(default_factory=dict)  # max_pages, max_words, max_abstract

    @classmethod
    def load(cls, root: Path) -> ProjectConfig:
        d = _json(root / META / "project.json")
        c = cls()
        for k, v in d.items():
            if k in cls.__dataclass_fields__ and k not in _PERSONAL and type(v) is type(getattr(c, k)):
                setattr(c, k, v)
        mine = _json(_personal_file()).get(_folder_key(root), {})
        for k in _PERSONAL:
            if type(mine.get(k)) is type(getattr(c, k)):
                setattr(c, k, mine[k])
        return c

    def save(self, root: Path) -> None:
        write_atomic(root / META / "project.json", json.dumps({k: v for k, v in self.__dict__.items() if k not in _PERSONAL}, indent=1).encode())
        f, key, blank = _personal_file(), _folder_key(root), ProjectConfig()
        mine = {k: getattr(self, k) for k in _PERSONAL}
        d = _json(f)
        if mine == {k: getattr(blank, k) for k in _PERSONAL}:
            if key not in d:
                return
            del d[key]
        else:
            d[key] = mine
        write_atomic(f, json.dumps(d, indent=1).encode())


# Decisions of the person at this computer. They are kept out of the project folder: a project from
# somebody else must not be able to declare itself trusted or to allow the use of an AI service.
_PERSONAL = ("trusted", "shell_escape", "extra_args", "ai_consent")


def _personal_file() -> Path:
    return paths.data_dir() / "trusted-projects.json"


def _folder_key(root: Path) -> str:
    return str(Path(root).resolve()).lower()


def _json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class Project:
    def __init__(self, root: Path, main: Path | None = None):
        self.root = Path(root).resolve()
        self.config = ProjectConfig.load(self.root)
        self._cache: dict[Path, tuple[str, Document, Facts]] = {}
        self.overlay: dict[Path, str] = {}  # unsaved editor text
        m = main or (self.root / self.config.main if self.config.main else None)
        self.main: Path | None = Path(m).resolve() if m and Path(m).is_file() else self.find_main()

    # -- files -------------------------------------------------------------
    def files(self) -> list[Path]:
        out = []
        for d, dirs, names in os.walk(self.root):
            dirs[:] = sorted(x for x in dirs if x not in IGNORED_DIRS and not x.startswith("."))
            out += [Path(d) / n for n in sorted(names)]
        return out

    def mains(self) -> list[Path]:
        """Files that can be compiled, the most likely one first."""
        scored = []
        for p in self.files():
            if p.suffix.lower() not in (".tex", ".ltx"):
                continue
            try:
                t = read_text(p)
            except OSError:
                continue
            if not _DOCCLASS.search(t) or not _BEGINDOC.search(t):
                continue
            s = _MAIN_NAMES.get(p.stem.lower(), 0) - 3 * (len(p.relative_to(self.root).parts) - 1)
            s += 2 * bool(re.search(r"\\bibliography|\\begin\{thebibliography|\\printbibliography", t)) + min(len(t) / 30000, 2)
            if re.search(r"\\documentclass(\[[^\]]*\])?\{(standalone|letter|beamer)\}", t):
                s -= 6
            if re.search(r"cover|response|rebuttal|highlight|supplement|letter", p.stem, re.I):
                s -= 4
            scored.append((s, p))
        return [p for _, p in sorted(scored, key=lambda x: (-x[0], str(x[1])))]

    def find_main(self) -> Path | None:
        m = self.mains()
        return m[0] if m else None

    def rel(self, p: Path) -> str:
        try:
            return Path(p).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(p)

    # -- parsing -----------------------------------------------------------
    def text(self, p: Path) -> str:
        return self.overlay[p] if p in self.overlay else read_text(p)

    def parsed(self, p: Path) -> tuple[Document, Facts]:
        t = self.text(p)
        hit = self._cache.get(p)
        if hit and hit[0] == t:
            return hit[1], hit[2]
        pkg = p.suffix.lower() in (".sty", ".cls")
        if self.main and p != self.main and not pkg and self.main in self._cache:
            d = parse_body(t, self._cache[self.main][1])
        else:
            d = parse(t, package=pkg)
        f = facts(d)
        self._cache[p] = (t, d, f)
        return d, f

    # -- resolution --------------------------------------------------------
    def _candidate(self, name: str, base: Path) -> Path | None:
        """A file inside the project. Paths that leave it are not followed."""
        for d in (self.main.parent if self.main else self.root, base):
            try:
                p = (d / name).resolve()
                if p.is_file() and p.is_relative_to(self.root):
                    return p
            except (OSError, ValueError):
                pass
        return None

    def resolve_tex(self, name: str, base: Path) -> Path | None:
        return self._candidate(name + ".tex", base) or self._candidate(name, base)

    def graphics_dirs(self) -> list[str]:
        return ["", *(self.parsed(self.main)[1].graphics_dirs if self.main else [])]

    def resolve_image(self, name: str, base: Path) -> Path | None:
        for d in self.graphics_dirs():
            full = (d.rstrip("/") + "/" + name) if d.strip("./") else name
            if hit := self._candidate(full, base):
                return hit
            for e in IMAGE_EXTS:
                if hit := self._candidate(full + e, base) or self._candidate(full + e.upper(), base):
                    return hit
        return None

    def tex_files(self) -> list[Path]:
        """The main file and everything it inputs, in reading order."""
        out: list[Path] = []

        def go(p: Path) -> None:
            if p in out or len(out) > 2000:
                return
            out.append(p)
            for name, _ in self.parsed(p)[1].inputs:
                if hit := self.resolve_tex(name, p.parent):
                    go(hit)

        if self.main:
            go(self.main)
        return out

    def deps(self) -> list[Dep]:
        out: list[Dep] = []
        for p in self.tex_files():
            _, f = self.parsed(p)
            b = p.parent
            out += [Dep("tex", n, self.resolve_tex(n, b), p, i) for n, i in f.inputs]
            out += [Dep("image", n, self.resolve_image(n, b), p, i) for n, i in f.graphics if "#" not in n and "\\" not in n]
            out += [Dep("bib", n, self._candidate(strip_ext(n, ".bib") + ".bib", b), p, i) for n, i in f.bibs]
            out += [Dep("other", n, self._candidate(n, b), p, i) for n, i in f.others]
            for n, _, i in f.packages:
                if hit := self._candidate(n + ".sty", b):
                    out.append(Dep("style", n, hit, p, i))
            d = self.parsed(p)[0]
            if (m := d.macro("documentclass")) and (hit := self._candidate(m.arg().strip() + ".cls", b)):
                out.append(Dep("class", m.arg(), hit, p, m.start))
            if (m := d.macro("bibliographystyle")) and (hit := self._candidate(m.arg().strip() + ".bst", b)):
                out.append(Dep("style", m.arg(), hit, p, m.start))
        return out

    def bib_files(self) -> list[Path]:
        seen: list[Path] = []
        for d in self.deps():
            if d.kind == "bib" and d.path and d.path not in seen:
                seen.append(d.path)
        return seen

    def unused_images(self) -> list[Path]:
        used = {d.path for d in self.deps() if d.kind == "image"}
        tex = "\n".join(self.text(p) for p in self.tex_files())
        out = []
        for p in self.files():
            if p.suffix.lower() not in IMAGE_EXTS or p in used or p == (self.main.with_suffix(".pdf") if self.main else None):
                continue
            if p.stem in tex:  # named in a macro the resolver does not follow
                continue
            if any(u and u.stem == p.stem and u.parent == p.parent for u in used):
                continue  # another format of a used image
            out.append(p)
        return out

    @property
    def build_dir(self) -> Path:
        return (self.main.parent if self.main else self.root) / BUILD

    @property
    def pdf(self) -> Path | None:
        return self.build_dir / (self.main.stem + ".pdf") if self.main else None
