"""Where the application keeps its files.

``LJE_HOME`` moves everything (used by the portable version and the tests).
A file called ``portable.flag`` next to the executable does the same.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
from pathlib import Path


def frozen_dir() -> Path | None:
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def is_portable() -> bool:
    d = frozen_dir()
    return bool(d and (d / "portable.flag").exists())


def _take_over(old: Path, new: Path) -> None:
    """The program was called Galley Studio at first. Its settings and LaTeX move along."""
    if not old.is_dir():
        return
    try:
        old.rename(new)
    except OSError:  # the old program is still open: copy all but its LaTeX, which is large
        with contextlib.suppress(OSError):
            shutil.copytree(old, new, ignore=lambda d, names: {"texlive"} & set(names) if Path(d) == old else set())


def data_dir() -> Path:
    if env := os.environ.get("LJE_HOME"):
        p = Path(env)
    elif is_portable():
        p = frozen_dir() / "data"
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        p = base / "LaTeXJournalEditor"
        if not p.exists():
            _take_over(base / "GalleyStudio", p)
    elif sys.platform == "darwin":
        p = Path.home() / "Library/Application Support/LaTeXJournalEditor"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "latex-journal-editor"
    p.mkdir(parents=True, exist_ok=True)
    return p.resolve()


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p.resolve()  # AppData can be redirected


def bundled_texlive() -> Path | None:
    """TeX Live shipped by the offline installer or portable version."""
    d = frozen_dir()
    if d and (d / "texlive").is_dir():
        return d / "texlive"
    return None


def private_texlive() -> Path:
    if env := os.environ.get("LJE_TEXLIVE"):
        return Path(env)
    return bundled_texlive() or data_dir() / "texlive"


def resources() -> Path:
    base = Path(getattr(sys, "_MEIPASS", "")) / "latexjournaleditor" if getattr(sys, "frozen", False) else Path(__file__).parents[1]
    return base / "resources"


def samples_dir() -> Path | None:
    for p in (resources() / "samples", Path(__file__).parents[3] / "samples"):
        if p.is_dir():
            return p
    return None
