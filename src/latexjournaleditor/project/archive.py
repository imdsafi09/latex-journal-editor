"""ZIP import and export. Imported archives are treated as hostile."""

from __future__ import annotations

import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from .model import ARTIFACTS, BUILD, META, Project

MAX_FILES = 20000
MAX_TOTAL = 2 << 30
_BAD = set('<>:"|?*')
_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class UnsafeArchive(ValueError):
    pass


def safe_extract(archive: Path, dest: Path) -> Path:
    """Extract and return the project root (a single top folder is entered)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise FileExistsError(f"{dest} is not empty")
    total = 0
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if len(infos) > MAX_FILES:
            raise UnsafeArchive(f"The archive has more than {MAX_FILES} entries")
        for i in infos:
            name = i.filename.replace("\\", "/")
            p = PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or any(_BAD & set(x) for x in p.parts):
                raise UnsafeArchive(f"Unsafe path in archive: {i.filename!r}")
            if any(x.split(".")[0].strip().lower() in _DEVICES for x in p.parts):
                raise UnsafeArchive(f"Reserved file name in archive: {i.filename!r}")
            if stat.S_ISLNK(i.external_attr >> 16):
                raise UnsafeArchive(f"The archive contains a link: {i.filename!r}")
        for i in infos:
            p = PurePosixPath(i.filename.replace("\\", "/"))
            if i.is_dir() or "__MACOSX" in p.parts or META in p.parts or ".git" in p.parts or p.name in (".DS_Store", "Thumbs.db") or not p.parts:
                continue
            out = dest.joinpath(*p.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(out, "wb") as f:
                while chunk := src.read(1 << 20):
                    total += len(chunk)  # counted while reading: the header can lie
                    if total > MAX_TOTAL:
                        raise UnsafeArchive("The archive expands to more than 2 GB")
                    f.write(chunk)
    entries = list(dest.iterdir())
    while len(entries) == 1 and entries[0].is_dir():
        dest = entries[0]
        entries = list(dest.iterdir())
    return dest


def import_any(source: Path, dest: Path) -> Path:
    """Copy a directory, ZIP or single file into ``dest``; the source is only read."""
    source, dest = Path(source), Path(dest)
    if source.is_dir():
        shutil.copytree(source, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns(BUILD, META, ".git", "__MACOSX"))
        return dest
    if zipfile.is_zipfile(source) and source.suffix.lower() not in (".docx", ".xlsx"):
        return safe_extract(source, dest)
    dest.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() in (".tex", ".ltx"):  # a lone main file
        # Copy only what it uses. Its folder may be "Downloads".
        proj = Project(source.parent, source)
        for p in {proj.main, *(d.path for d in proj.deps() if d.path)}:
            out = dest / proj.rel(p)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out)
    else:
        shutil.copy2(source, dest)
    return dest


def is_artifact(p: Path) -> bool:
    n = p.name.lower()
    if n.endswith(".galley"):  # opens the folder on this computer
        return True
    return any(n.endswith(e) for e in ARTIFACTS)


def export_zip(root: Path, dest: Path, keep_artifacts: bool = False) -> int:
    """The whole project. Returns the number of files."""
    files = [p for p in Project(root).files() if keep_artifacts or not is_artifact(p)]
    return _zip(files, root, dest)


def _zip(files: list[Path], root: Path, dest: Path) -> int:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    n = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            if p.resolve() in (tmp.resolve(), dest.resolve()):
                continue
            z.write(p, Path(p).resolve().relative_to(Path(root).resolve()).as_posix())
            n += 1
    tmp.replace(dest)
    return n


def submission_files(proj: Project, include_bbl: bool = True) -> tuple[list[tuple[Path, str]], list[str]]:
    """Only the files the manuscript needs: [(path, name in archive)], and problems."""
    if not proj.main:
        return [], ["The project has no main .tex file"]
    files: dict[Path, str] = {proj.main: proj.rel(proj.main)}
    problems = []
    for d in proj.deps():
        if d.path:
            files[d.path] = proj.rel(d.path)
        elif d.kind in ("tex", "image", "bib"):
            problems.append(f"Missing {d.kind} file: {d.ref} (used in {proj.rel(d.file)})")
    # Local style files can load each other; ship every one next to the main file.
    for p in proj.files():
        if p.suffix.lower() in (".cls", ".sty", ".bst", ".clo", ".bbx", ".cbx") and p.parent in (proj.root, proj.main.parent):
            files.setdefault(p, proj.rel(p))
    # Images a class needs (journal logos) sit next to it and are not named in the manuscript.
    for p in proj.files():
        if "supplement" in p.name.lower() and not is_artifact(p):
            files.setdefault(p, proj.rel(p))
    if include_bbl:
        bbl = proj.build_dir / (proj.main.stem + ".bbl")
        if bbl.is_file():
            files[bbl] = proj.rel(proj.main.with_suffix(".bbl"))
        elif proj.bib_files():
            problems.append("No .bbl file: build the project once before packaging")
    return sorted(files.items(), key=lambda x: x[1]), problems


def export_submission(proj: Project, dest: Path, include_bbl: bool = True) -> tuple[list[str], list[str]]:
    files, problems = submission_files(proj, include_bbl)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for p, name in files:
            z.write(p, name)
    return [n for _, n in files], problems
