"""The TeX Live package database, kept locally.

Finding which package has a file, searching, and looking for updates need no
network once the database is there, and installing needs only the packages
themselves. The database is checked against its published SHA-512.
"""

from __future__ import annotations

import contextlib
import hashlib
import lzma
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..core import paths, process
from .provision import Container, Progress, _get, closure, download_repository, fast_mirrors

WEEK = 7 * 86400
_lock = threading.RLock()


@dataclass
class Entry(Container):
    revision: str = ""
    title: str = ""
    files: list[str] = field(default_factory=list)


def read_full(text: str) -> dict[str, Entry]:
    db: dict[str, Entry] = {}
    for block in text.split("\n\n"):
        e = Entry("", 0, "", [])
        run = False
        for ln in block.split("\n"):
            if ln.startswith(" "):
                if run:
                    e.files.append(ln.strip().split(" ", 1)[0])
                continue
            k, _, v = ln.partition(" ")
            run = k == "runfiles"
            if k == "name":
                e.name = v
            elif k == "depend":
                e.depends.append(v)
            elif k == "containersize":
                e.size = int(v)
            elif k == "containerchecksum":
                e.sha512 = v
            elif k == "revision":
                e.revision = v
            elif k == "shortdesc":
                e.title = v
        if e.name and not e.name.startswith("00texlive"):
            db[e.name] = e
    return db


class Index:
    def __init__(self, repository: str, folder: Path | None = None, keep: bool = False):
        self.repository, self.keep = repository, keep
        self.dir = folder or paths.sub("tex-packages")
        self._db: dict[str, Entry] | None = None
        self._files: dict[str, list[str]] = {}
        self._stamp = 0.0
        self.mirrors: list[str] = []

    @property
    def file(self) -> Path:
        return self.dir / "tlpkg/texlive.tlpdb"

    def _mirrors(self, progress: Progress) -> list[str]:
        if not self.mirrors:
            self.mirrors = [self.repository] if self.repository.startswith("file:") else fast_mirrors(self.repository, progress)[:5]
        return self.mirrors

    def refresh(self, progress: Progress = lambda m, f: None, force: bool = False, token: process.CancelToken | None = None) -> None:
        """Fetch the database when it is missing or a week old."""
        with _lock:
            fresh = self.file.is_file() and time.time() - self.file.stat().st_mtime < WEEK
            if fresh and not force:
                return
            tl = self.dir / "tlpkg"
            tl.mkdir(parents=True, exist_ok=True)
            try:
                base = self._mirrors(progress)[0]
                progress("Downloading the package list", -1)
                tmp = {n: tl / (n + ".new") for n in ("texlive.tlpdb.xz", "texlive.tlpdb.sha512", "texlive.tlpdb.sha512.asc")}
                for n, f in tmp.items():
                    f.unlink(missing_ok=True)
                    _get(f"{base}/tlpkg/{n}", f, token)
                raw = lzma.decompress(tmp["texlive.tlpdb.xz"].read_bytes())
                if hashlib.sha512(raw).hexdigest() != tmp["texlive.tlpdb.sha512"].read_text().split()[0]:
                    raise RuntimeError("The package list does not match its checksum. Try again.")
                for n, f in tmp.items():
                    f.replace(tl / n)
                self.file.write_bytes(raw)
                self._db = None
            except (OSError, RuntimeError):
                if not self.file.is_file() or force:
                    raise
                # Offline: the older list still works

    @property
    def db(self) -> dict[str, Entry]:
        with _lock:
            st = self.file.stat().st_mtime
            if self._db is None or st != self._stamp:
                self._db = read_full(self.file.read_text("utf-8", "replace"))
                self._stamp = st
                self._files = {}
                for e in self._db.values():
                    for f in e.files:
                        self._files.setdefault(f.rsplit("/", 1)[-1].lower(), []).append(e.name)
            return self._db

    def provider(self, file: str) -> str:
        """The package that contains a file, preferring one with the same name."""
        _ = self.db
        f = file.lower()
        c = [p for p in self._files.get(f, []) if "." not in p]
        stem = f.rsplit(".", 1)[0]
        return next((p for p in c if p.lower() == stem), min(c, key=lambda p: ("dev" in p, len(p))) if c else "")

    def missing(self, names: list[str], installed: set[str]) -> list[Container]:
        """The packages and dependencies that are not installed yet."""
        return [c for c in closure(self.db, names) if c.name not in installed]

    def fetch(self, names: list[str], progress: Progress = lambda m, f: None, token: process.CancelToken | None = None) -> Path:
        """Download exactly these packages. Returns the local repository."""
        for attempt in (0, 1):
            try:
                download_repository(names, self.dir, self._mirrors(progress), progress, token, exact=True)
                return self.dir
            except RuntimeError:
                if attempt or (token and token.cancelled):
                    raise
                self.refresh(progress, force=True, token=token)  # the servers moved on
        return self.dir

    def clean(self) -> None:
        if self.keep:
            return
        with contextlib.suppress(OSError):
            shutil.rmtree(self.dir / "archive")
