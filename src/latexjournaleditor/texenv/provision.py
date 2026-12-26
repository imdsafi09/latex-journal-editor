"""Installs a private TeX Live without administrator rights.

Uses the official ``install-tl``. The archive is checked against the published
SHA-512 before anything in it runs.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import http.client
import lzma
import shutil
import sys
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path

from ..core import paths, process
from .detect import Distribution, private

Progress = Callable[[str, float], None]  # message, fraction (-1 = unknown)

COLLECTIONS = {
    "publishing": [
        "basic", "latex", "latexrecommended", "latexextra", "mathscience", "bibtexextra", "publishers",
        "fontsrecommended", "pictures", "luatex", "xetex", "binextra", "plaingeneric", "langenglish", "langeuropean",
    ],
    "compact": ["basic", "latex", "latexrecommended", "fontsrecommended", "luatex", "xetex"],
}
# Added on top of the compact profile so that common journals work at once.
COMPACT_EXTRAS = """latexmk totcount subfloat biber biblatex synctex ieeetran elsarticle els-cas-templates acmart llncs revtex
algorithms algorithmicx algorithm2e cleveref siunitx multirow subfig caption preview preprint glossaries glossaries-extra
natbib cite enumitem makecell threeparttable adjustbox collectbox tabu appendix pgfplots pgf orcidlink academicons
fontawesome5 newtx txfonts stix2-type1 latexdiff texcount chktex lipsum ulem soul xcolor listings nomencl mfirstuc xfor
datatool lineno wrapfig comment textcase xstring totpages environ trimspaces ncctools hyperxmp ifmtarg inconsolata libertine
moreverb sttools footmisc epstopdf-pkg arydshln diagbox pict2e titlesec tocloft fancyhdr microtype
changepage boondox fontaxes ifoddpage relsize amscls amsfonts supertabular
anyfontsize accsupp bigfoot endfloat stix upquote framed zref draftwatermark pbalance aliascnt tocbibind translations xurl atenddvi
placeins sidecap floatrow threeparttablex xtab ltablex tabulary paralist titling tablefootnote textpos needspace algpseudocodex minted
tcolorbox mdframed cancel todonotes changes xifthen ifthenx bbm bbm-macros doublestroke mathdots units physics braket tensor cases
thmtools mleftright esint esvect yhmath stmaryrd fontawesome textgreek gensymb was subfigure circuitikz tikz-cd overpic svg animate
media9 biblatex-ieee biblatex-apa csquotes multibib bibunits doi acronym acro blindtext newpx libertinus kpfonts dblfloatfix scalerel
babel-german babel-french babel-spanish hyphen-german hyphen-french hyphen-spanish sfmath tikz-network mhchem chemfig chemformula
standalone oup-authoring-template mnras aastex achemso apa7 quantumarticle""".split()

SIZES = {"publishing": "1.3 GB download, 3.8 GB installed", "compact": "300 MB download, 800 MB installed"}
NEED_GB = {"publishing": 6, "compact": 2}


def profile_text(root: Path, scheme: str) -> str:
    year = root / "current"
    lines = [
        "selected_scheme scheme-custom",
        f"TEXDIR {year.as_posix()}",
        f"TEXMFLOCAL {(root / 'texmf-local').as_posix()}",
        f"TEXMFSYSCONFIG {(year / 'texmf-config').as_posix()}",
        f"TEXMFSYSVAR {(year / 'texmf-var').as_posix()}",
        f"TEXMFHOME {(root / 'texmf-home').as_posix()}",
        f"TEXMFCONFIG {(root / 'user-config').as_posix()}",
        f"TEXMFVAR {(root / 'user-var').as_posix()}",
        "instopt_adjustpath 0",
        "instopt_adjustrepo 1",
        "instopt_portable 0",
        "tlpdbopt_install_docfiles 0",
        "tlpdbopt_install_srcfiles 0",
        "tlpdbopt_autobackup 2",
        "tlpdbopt_create_formats 1",
        "tlpdbopt_desktop_integration 0",
        "tlpdbopt_file_assocs 0",
        "tlpdbopt_w32_multi_user 0",
        *(f"collection-{c} 1" for c in COLLECTIONS[scheme]),
    ]
    return "\n".join(lines) + "\n"


def _download(url: str, dest: Path, progress: Progress, token: process.CancelToken | None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "LaTeXJournalEditor"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while chunk := r.read(1 << 18):
            if token and token.cancelled:
                raise InterruptedError("cancelled")
            f.write(chunk)
            got += len(chunk)
            progress(f"Downloading the TeX Live installer ({got >> 20} MB)", got / total if total else -1)


MIRRORS = [
    "https://mirrors.jlu.edu.cn/CTAN", "https://mirrors.hit.edu.cn/CTAN", "https://mirrors.aliyun.com/CTAN", "https://mirrors.sustech.edu.cn/CTAN", "https://mirrors.mit.edu/CTAN",
    "https://ctan.math.illinois.edu", "https://ftp.fau.de/ctan", "https://ftp.gwdg.de/pub/ctan", "https://ftp.jaist.ac.jp/pub/CTAN", "https://mirror.aarnet.edu.au/pub/CTAN",
    "https://ctan.mirrors.hoobly.com", "https://mirror.las.iastate.edu/tex-archive",
]
_UA = {"User-Agent": "LaTeXJournalEditor"}


def newest_first(found: list[tuple[float, str, float]]) -> list[str]:
    """(bytes per second, address, time of the package list). Servers are up to a few days behind the
    main one. Mixing states breaks checksums, and an old list hides updates."""
    top = max((m for _, _, m in found), default=0)
    new = [x for x in found if top - x[2] < 3600]
    if new and new[0][0] < 100_000:  # the only current servers are very slow
        new += [x for x in found if x not in new]
    return list(dict.fromkeys(b for _, b, _ in new))


def fast_mirrors(repository: str, progress: Progress = lambda m, f: None) -> list[str]:
    """Mirrors that answer and have the newest state, fastest first. The CTAN redirector is asked too, but it can pick a dead one."""

    def probe(base: str) -> tuple[float, str, float]:
        t0, got = time.monotonic(), 0
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{base}/tlpkg/texlive.tlpdb.xz", headers=_UA), timeout=8) as r:
                base = r.geturl().rsplit("/tlpkg/", 1)[0]
                try:
                    made = parsedate_to_datetime(r.headers["Last-Modified"]).timestamp()
                except (TypeError, ValueError):
                    made = 0.0
                while time.monotonic() - t0 < 6 and (c := r.read(1 << 14)):
                    got += len(c)
        except (OSError, http.client.HTTPException):
            return 0.0, "", 0.0
        return got / (time.monotonic() - t0), base, made

    progress("Looking for fast download servers", -1)
    cand = [repository] * 2 + ([f"{m}/systems/texlive/tlnet" for m in MIRRORS] if "ctan.org" in repository else [])
    with concurrent.futures.ThreadPoolExecutor(len(cand)) as ex:
        found = sorted({r for r in ex.map(probe, cand) if r[0] > 1024}, reverse=True)
    out = newest_first(found)
    if not out:
        raise RuntimeError("No TeX Live download server could be reached. Check the internet connection.")
    return out


@dataclass
class Container:
    name: str
    size: int
    sha512: str
    depends: list[str]


def read_tlpdb(text: str) -> dict[str, Container]:
    db = {}
    for block in text.split("\n\n"):
        c = Container("", 0, "", [])
        for ln in block.splitlines():
            k, _, v = ln.partition(" ")
            if k == "name":
                c.name = v
            elif k == "depend":
                c.depends.append(v)
            elif k == "containersize":
                c.size = int(v)
            elif k == "containerchecksum":
                c.sha512 = v
        if c.name:
            db[c.name] = c
    return db


def closure(db: dict[str, Container], roots: list[str], arch: str = "windows") -> list[Container]:
    seen: dict[str, Container] = {}
    todo = list(roots)
    while todo:
        n = todo.pop()
        n = n[:-5] + "." + arch if n.endswith(".ARCH") else n
        if n in seen or n not in db:
            continue
        seen[n] = db[n]
        todo += db[n].depends
        if f"{n}.{arch}" in db:
            todo.append(f"{n}.{arch}")
    return [c for c in seen.values() if c.size]


def _get(url: str, dest: Path, token: process.CancelToken | None, on_bytes: Callable[[int], None] = lambda n: None) -> None:
    """Download with resume. A stalled server times out instead of blocking."""
    have = dest.stat().st_size if dest.exists() else 0
    h = dict(_UA) | ({"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=20) as r, open(dest, "ab" if have and r.status == 206 else "wb") as f:
        while c := r.read(1 << 15):
            if token and token.cancelled:
                raise InterruptedError("cancelled")
            f.write(c)
            on_bytes(len(c))


def download_repository(roots: list[str], repo: Path, mirrors: list[str], progress: Progress, token: process.CancelToken | None = None, workers: int = 12, exact: bool = False) -> None:
    """Fetch the packages into a local TeX Live repository, from several servers at once.

    Every file is checked against the SHA-512 in the package database, and files that
    are already there are kept, so an interrupted download continues where it stopped.
    ``exact`` takes the database that is there and only the named packages, without dependencies.
    """
    (repo / "tlpkg").mkdir(parents=True, exist_ok=True)
    (repo / "archive").mkdir(exist_ok=True)
    # Database and archives must come from the same state of the repository.
    base = mirrors[0]
    for n in () if exact else ("texlive.tlpdb.xz", "texlive.tlpdb.sha512", "texlive.tlpdb.sha512.asc"):
        f = repo / "tlpkg" / n
        if not f.is_file() or n.endswith(".xz") and time.time() - f.stat().st_mtime > 86400:
            f.unlink(missing_ok=True)
            _get(f"{base}/tlpkg/{n}", f, token)
    raw = (repo / "tlpkg/texlive.tlpdb").read_bytes() if exact else lzma.decompress((repo / "tlpkg/texlive.tlpdb.xz").read_bytes())
    if hashlib.sha512(raw).hexdigest() != (repo / "tlpkg/texlive.tlpdb.sha512").read_text().split()[0]:
        for n in ("texlive.tlpdb.xz", "texlive.tlpdb.sha512"):
            (repo / "tlpkg" / n).unlink()
        raise RuntimeError("The package database does not match its checksum. Try again.")
    db = read_tlpdb(raw.decode("utf-8", "replace"))
    if exact:
        need = [db[n] for n in roots if n in db and db[n].size]
    else:
        (repo / "tlpkg/texlive.tlpdb").write_bytes(raw)
        need = closure(db, roots)
    total = sum(c.size for c in need) or 1
    lock = threading.Lock()
    state = {"bytes": 0, "files": 0}
    failed: list[str] = []

    def good(c: Container, f: Path) -> bool:
        return f.is_file() and f.stat().st_size == c.size and hashlib.sha512(f.read_bytes()).hexdigest() == c.sha512

    def one(job: tuple[int, Container]) -> None:
        i, c = job
        f = repo / "archive" / f"{c.name}.tar.xz"
        ok = good(c, f)
        part = f.with_suffix(".part")
        for k in range(0 if ok else 3 * len(mirrors)):
            if token and token.cancelled:
                return
            try:
                _get(f"{mirrors[(i + k) % len(mirrors)]}/archive/{c.name}.tar.xz", part, token)
                if good(c, part):
                    part.replace(f)
                    ok = True
                    break
                part.unlink(missing_ok=True)
            except (OSError, http.client.HTTPException):
                time.sleep(0.3)
        with lock:
            state["files"] += 1
            state["bytes"] += c.size
            if not ok:
                failed.append(c.name)
            progress(f"Downloaded {state['bytes'] >> 20} of {total >> 20} MB ({state['files']} of {len(need)} packages)", state["bytes"] / total)

    # Large files first, so that the end is not one slow download.
    jobs = list(enumerate(sorted(need, key=lambda c: -c.size)))
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, jobs))
    if token and token.cancelled:
        raise InterruptedError("cancelled")
    if failed:
        raise RuntimeError(f"{len(failed)} packages could not be downloaded ({', '.join(failed[:5])}). Start again to continue where it stopped.")


def check_target(root: Path, scheme: str = "publishing") -> str | None:
    """A reason why TeX Live cannot be installed here, or None."""
    if not str(root).isascii():
        return "The folder name contains non-ASCII characters, which TeX Live does not support. Choose another folder."
    root.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root.parent).free < (NEED_GB[scheme] << 30):
        return f"At least {NEED_GB[scheme]} GB of free disk space is needed."
    return None


def install(
    scheme: str = "publishing",
    root: Path | None = None,
    repository: str = "https://mirror.ctan.org/systems/texlive/tlnet",
    progress: Progress = lambda m, f: None,
    token: process.CancelToken | None = None,
    keep_repository: bool = False,
) -> Distribution:
    root = Path(root or paths.private_texlive())
    if why := check_target(root, scheme):
        raise RuntimeError(why)
    root.mkdir(parents=True, exist_ok=True)
    flag = root / ".installing"
    flag.write_text(scheme)
    work = root / "_installer"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()

    mirrors = fast_mirrors(repository, progress)[:5]
    repo = root / "_repository"
    roots = [f"collection-{c}" for c in COLLECTIONS[scheme]] + ["scheme-infraonly", "tlgs.windows", "tlperl.windows"] + (COMPACT_EXTRAS if scheme == "compact" else [])
    download_repository(roots, repo, mirrors, progress, token)
    want, mirror = "", mirrors[0]
    for m in mirrors:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{m}/install-tl.zip.sha512", headers=_UA), timeout=30) as r:
                want, mirror = r.read().split()[0].decode().lower(), m
            break
        except OSError:
            continue
    if not want:
        raise RuntimeError("The TeX Live installer could not be downloaded")
    archive = work / "install-tl.zip"
    _download(f"{mirror}/install-tl.zip", archive, progress, token)
    if hashlib.sha512(archive.read_bytes()).hexdigest() != want:
        raise RuntimeError("The TeX Live installer does not match its published checksum. Nothing was installed.")
    progress("Unpacking the installer", -1)
    with zipfile.ZipFile(archive) as z:
        z.extractall(work)
    src = next(work.glob("install-tl-*/"))
    prof = work / "lje.profile"
    prof.write_text(profile_text(root, scheme), "utf-8")

    def line(s: str) -> None:
        # "Installing [0123/2345, time/total: 01:20/12:00]: name [12k]"
        if s.startswith("Installing [") and "/" in s:
            try:
                a, b = s[12:].split(",", 1)[0].split("/")
                progress(f"Installing package {int(a)} of {int(b)}: {s.split(']: ', 1)[-1]}", int(a) / int(b))
                return
            except ValueError:
                pass
        progress(s, -1)

    launcher = [src / "install-tl-windows.bat"] if sys.platform == "win32" else ["perl", src / "install-tl"]
    common = ["-no-gui", "-profile", prof, "-repository", repo.as_posix()]
    r = process.run([*launcher, *common], cwd=src, token=token, on_line=line)
    if r.cancelled:
        raise InterruptedError("cancelled")
    flag.unlink(missing_ok=True)
    dist = private() if root == paths.private_texlive() else None
    if dist is None:
        from .detect import _bindir_in, _tl_version

        b = _bindir_in(root)
        if not b:
            flag.write_text(scheme)
            raise RuntimeError("TeX Live installation failed:\n" + "\n".join(r.output.splitlines()[-15:]))
        dist = Distribution("texlive", b, True, _tl_version(b))
    if scheme == "compact":
        from .index import Index
        from .packages import PackageManager

        progress("Adding journal classes and common packages", -1)
        pm = PackageManager(dist)
        pm.ix = Index(repository, repo, keep=True)
        pm.install(COMPACT_EXTRAS, on_line=line, token=token)
    # Later updates come from the internet again.
    process.run([dist.tool("tlmgr"), "option", "repository", repository], env=dist.env(), timeout=120)
    shutil.rmtree(work, ignore_errors=True)
    if not keep_repository:
        shutil.rmtree(repo, ignore_errors=True)
    return dist
