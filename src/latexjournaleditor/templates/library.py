"""The user's journal templates: download, import, versions, notes."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import tempfile
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..core import paths
from ..core.fsutil import write_atomic
from ..project.archive import import_any
from ..project.model import Project
from .catalog import BY_ID, CATALOG, Entry
from .unpack import unpack

CTAN = "https://mirrors.ctan.org/macros/latex/contrib/{}.zip"


@dataclass
class Stored:
    id: str
    name: str
    publisher: str
    version: str
    path: Path
    source: str
    added: str
    notes: str = ""
    sample: str = ""
    favourite: bool = False


def fetch(url: str, dest: Path, tries: int = 5, progress: Callable[[str, float], None] = lambda m, f: None) -> None:
    """Download with retries: the CTAN redirector sometimes picks a dead mirror."""
    last: Exception | None = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "LaTeXJournalEditor"})
            with urllib.request.urlopen(req, timeout=20) as r, open(dest, "wb") as f:
                total, got = int(r.headers.get("Content-Length") or 0), 0
                while c := r.read(1 << 16):
                    f.write(c)
                    got += len(c)
                    progress(f"Downloading {url.rsplit('/', 1)[-1]}", got / total if total else -1)
            if total and got != total:
                raise OSError("incomplete download")
            return
        except OSError as e:
            last = e
            time.sleep(0.5 * k)
    raise RuntimeError(f"Download failed after {tries} attempts: {last}")


class Library:
    def __init__(self, root: Path | None = None):
        self.root = Path(root or paths.sub("templates")).resolve()

    # One small file per template version, so that two running copies never overwrite each other's list
    def _load(self) -> list[dict]:
        out = []
        for f in sorted(self.root.glob("*/*.json")):
            try:
                d = json.loads(f.read_text("utf-8"))
                if isinstance(d, dict) and {"id", "name", "publisher", "version", "digest", "dir", "source", "added"} <= d.keys():
                    out.append(d)
            except (OSError, ValueError):
                continue
        return out

    def _put(self, r: dict) -> None:
        write_atomic(self.root / f"{r['dir']}.json", json.dumps(r, indent=1, ensure_ascii=False).encode())

    def stored(self) -> list[Stored]:
        out = []
        for r in self._load():
            p = self.root / r["dir"]
            if p.is_dir():
                out.append(Stored(r["id"], r["name"], r["publisher"], r["version"], p, r["source"], r["added"], r.get("notes", ""), r.get("sample", ""), r.get("favourite", False)))
        return out

    def latest(self, id: str) -> Stored | None:
        hits = [s for s in self.stored() if s.id == id]
        return max(hits, key=lambda s: s.added) if hits else None

    def search(self, term: str) -> list[tuple[Entry | None, Stored | None]]:
        """Catalogue entries and own templates that match."""
        words = term.lower().split()
        hit = lambda *s: all(any(w in x.lower() for x in s) for w in words)
        out: list[tuple[Entry | None, Stored | None]] = [(e, self.latest(e.id)) for e in CATALOG if hit(e.name, e.publisher, e.cls, e.id)]
        out += [(None, s) for s in self.stored() if s.id not in BY_ID and hit(s.name, s.publisher, s.notes, s.id)]
        return out

    def add(self, source: Path, name: str, publisher: str = "", id: str = "", origin: str = "", sample: str = "", notes: str = "") -> Stored:
        """Import a ZIP, directory or class file. The same content is stored only once."""
        id = id or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "template"
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            root = import_any(source, Path(tmp).resolve() / "x").resolve()
            files = Project(root).files()
            if not any(p.suffix.lower() in (".cls", ".tex", ".sty", ".dtx") for p in files):
                raise ValueError("This does not look like a LaTeX template: it has no .cls, .sty or .tex file")
            h = hashlib.sha256()
            for p in sorted(files):
                h.update(p.relative_to(root).as_posix().encode() + p.read_bytes())
            digest = h.hexdigest()[:10]
            rows = self._load()
            if old := next((r for r in rows if r["id"] == id and r["digest"] == digest and (self.root / r["dir"]).is_dir()), None):
                return next(s for s in self.stored() if s.id == id and s.version == old["version"])
            rel = f"{id}/{digest}"
            dest = self.root / rel
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(root, dest)
        unpack(dest)
        self._put({"id": id, "name": name, "publisher": publisher, "version": find_version(dest) or digest, "digest": digest, "dir": rel, "source": origin or str(source),
                     "added": dt.datetime.now().isoformat(timespec="seconds"), "notes": notes, "sample": sample})
        return self.latest(id)

    def update_meta(self, s: Stored, **changes) -> None:
        for r in self._load():
            if self.root / r["dir"] == s.path:
                self._put(r | {k: v for k, v in changes.items() if k in ("name", "publisher", "notes", "sample", "favourite")})

    def remove(self, s: Stored) -> None:
        if s.path.is_relative_to(self.root) and s.path != self.root:
            s.path.with_name(s.path.name + ".json").unlink(missing_ok=True)
            shutil.rmtree(s.path, ignore_errors=True)

    def download(self, id: str, progress: Callable[[str, float], None] = lambda m, f: None) -> Stored:
        e = BY_ID[id]
        if not e.ctan:
            raise ValueError(f"{e.name} is only available from the publisher: {e.url}")
        url = CTAN.format(e.ctan)
        with tempfile.TemporaryDirectory() as tmp:
            z = Path(tmp) / f"{e.ctan}.zip"
            fetch(url, z, progress=progress)
            return self.add(z, e.name, e.publisher, e.id, url, e.sample)

    def directory(self, id: str) -> tuple[Path, str]:
        """A directory to convert to: the stored official template, else the starter file.

        Returns (path, preferred sample). The class of a starter comes from the TeX distribution."""
        if s := self.latest(id):
            sample = s.sample if s.sample and (s.path / s.sample).is_file() else ""
            if not sample and s.sample:
                hit = next(s.path.rglob(Path(s.sample).name), None)
                sample = hit.relative_to(s.path).as_posix() if hit else ""
            return s.path, sample
        e = BY_ID.get(id)
        if e and e.skeleton:
            return starter(e), "main.tex"
        raise ValueError(f"{e.name if e else id}: download the template from {e.url if e else 'the publisher'} and import it first")


def starter(e: Entry) -> Path:
    src = paths.resources() / "skeletons" / f"{e.skeleton}.tex"
    d = paths.sub("starters") / e.id
    d.mkdir(parents=True, exist_ok=True)
    text = src.read_bytes()
    if not (d / "main.tex").is_file() or (d / "main.tex").read_bytes() != text:
        write_atomic(d / "main.tex", text)
    return d


def find_version(root: Path) -> str:
    for p in sorted(root.rglob("*.cls")):
        if m := re.search(r"\\Provides(?:Expl)?Class\s*\{[^}]*\}\s*(?:%\s*)?[\[{]\s*([\d/.\-]{8,10})\s*[\]}]?\s*(?:\{?\s*(v?[\d.]+\w*))?", p.read_text("utf-8", "replace")[:20000]):
            return " ".join(x for x in m.groups() if x)
    return ""
