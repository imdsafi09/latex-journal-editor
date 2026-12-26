"""Templates that ship as documented source (.dtx with .ins): make the class files with docstrip."""

from __future__ import annotations

from pathlib import Path

from ..core import process
from ..core.fsutil import read_text


def needs_unpacking(root: Path) -> list[Path]:
    """The .ins files to run, or nothing when the template already holds its class."""
    ins = sorted(root.rglob("*.ins"), key=lambda p: (len(p.parts), p.name))
    top = [p for p in ins if not (list(p.parent.glob("*.cls")) + list(p.parent.glob("*.sty")) if p.parent == root else list(p.parent.glob("*.tex")))]
    return top[:6]


def unpack(root: Path, dist=None) -> list[str]:
    """Run docstrip with shell escape off and writing limited to the template folder. Returns the new files."""
    todo = needs_unpacking(root)
    if not todo:
        return []
    if dist is None:
        from ..texenv.detect import detect

        dist = detect()
    exe = dist and (dist.tool("pdftex") or dist.tool("tex"))
    if not exe:
        return []
    before = set(root.rglob("*"))
    env = dist.env({"openin_any": "p", "openout_any": "p", "shell_escape": "f"})
    safe = ["--disable-installer", "--disable-write18"] if dist.kind == "miktex" else ["-no-shell-escape"]
    for p in todo:
        if "docstrip" in read_text(p):
            process.run([exe, "-interaction=nonstopmode", *safe, p.name], cwd=p.parent, env=env, timeout=60, memory_mb=1024, max_processes=4)
    new = [p for p in root.rglob("*") if p not in before and p.is_file()]
    for p in new:
        if p.suffix == ".log":
            p.unlink(missing_ok=True)
    return [p.relative_to(root).as_posix() for p in new if p.is_file()]
