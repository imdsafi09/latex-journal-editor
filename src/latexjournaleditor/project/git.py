"""Git through the git command, when it is installed."""

from __future__ import annotations

import shutil
from pathlib import Path

from ..core import process
from .model import BUILD, META


class Git:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.exe = shutil.which("git")

    def run(self, *a: str, timeout: float = 60) -> process.Result:
        # Hooks and fsmonitor of an imported repository are programs; do not run them.
        safe = ["-c", "core.hooksPath=", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false"]
        return process.run([self.exe, *safe, *a], cwd=self.root, timeout=timeout)

    @property
    def available(self) -> bool:
        return self.exe is not None

    @property
    def is_repo(self) -> bool:
        return self.available and self.run("rev-parse", "--is-inside-work-tree").output.strip() == "true"

    def init(self) -> None:
        self._ok(self.run("init"))
        gi = self.root / ".gitignore"
        have = gi.read_text("utf-8") if gi.is_file() else ""
        add = [x for x in (f"{BUILD}/", f"{META}/", "*.aux", "*.log", "*.synctex.gz") if x not in have.splitlines()]
        gi.write_text(have + ("\n" if have and not have.endswith("\n") else "") + "\n".join(add) + "\n", "utf-8")

    @staticmethod
    def _ok(r: process.Result) -> str:
        if not r.ok:
            raise RuntimeError(r.output.strip() or "git failed")
        return r.output

    def status(self) -> list[tuple[str, str]]:
        return [(ln[:2], ln[3:].strip('"')) for ln in self._ok(self.run("status", "--porcelain")).splitlines() if len(ln) > 3]

    def branch(self) -> str:
        return self.run("symbolic-ref", "--short", "HEAD").output.strip()

    def commit(self, message: str, files: list[str] | None = None) -> str:
        self._ok(self.run("add", "--", *(files or ["."])))
        return self._ok(self.run("commit", "-m", message))

    def log(self, n: int = 100) -> list[tuple[str, str, str, str]]:
        r = self.run("log", f"-{n}", "--date=iso-strict", "--pretty=%h%x1f%ad%x1f%an%x1f%s")
        return [tuple(ln.split("\x1f")) for ln in r.output.splitlines() if ln.count("\x1f") == 3] if r.ok else []

    def diff(self, rev: str = "HEAD", file: str = "") -> str:
        return self._ok(self.run("diff", "--no-ext-diff", "--no-textconv", rev, *(["--", file] if file else [])))

    def show(self, rev: str, file: str) -> str:
        return self._ok(self.run("show", "--no-textconv", f"{rev}:{file}"))
