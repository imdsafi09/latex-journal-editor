"""Builds everything that is given to users.

    python scripts/build_release.py                        program, online installer, portable ZIP, wheel, sdist
    python scripts/build_release.py --tex DIR              also the offline installer and the offline portable ZIP
    python scripts/build_release.py --only app,portable    parts: app, installer, offline, portable, python

DIR is a TeX Live made with scripts/provision_runtime.py DIR compact. Results are in packaging/out/release.
"""

import argparse
import hashlib
import importlib.metadata as md
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packaging/out"
STAGE, REL, APP = OUT / "stage", OUT / "release", OUT / "dist/LaTeXJournalEditor"
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/latexjournaleditor/__init__.py").read_text())[1]
# What the program contains. The licence texts are copied from the installed packages.
SHIPPED = ["PySide6-Essentials", "shiboken6", "pypdfium2", "Pillow", "openpyxl", "et_xmlfile", "keyring", "jaraco.classes", "jaraco.functools", "jaraco.context", "more-itertools",
           "pywin32-ctypes", "qtawesome", "QtPy", "packaging", "anthropic", "httpx", "httpx2", "httpcore", "httpcore2", "truststore", "opentelemetry-api", "h11", "anyio", "idna", "certifi", "pydantic", "pydantic-core", "annotated-types",
           "typing-extensions", "typing-inspection", "jiter", "distro", "docstring-parser", "sniffio", "pyinstaller"]


def say(s: str) -> None:
    print(f"== {time.strftime('%H:%M:%S')} {s}", flush=True)


def run(*a, **k) -> None:
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True, errors="replace", **k)
    if r.returncode:
        sys.exit(f"{a[0]} failed:\n{(r.stdout + r.stderr)[-4000:]}")


def stage() -> None:
    shutil.rmtree(STAGE, ignore_errors=True)
    skip = shutil.ignore_patterns("_build", ".galley", "*.log", "*.aux")
    shutil.copytree(ROOT / "samples", STAGE / "samples", ignore=skip)
    lic = STAGE / "licenses"
    lic.mkdir(parents=True)
    missing = []
    for n in SHIPPED:
        try:
            d = md.distribution(n)
        except md.PackageNotFoundError:
            continue
        fs = [f for f in d.files or [] if (re.search(r"licen[cs]e|copying|notice|copyright", f.name, re.I) or "licenses" in f.parts) and f.suffix.lower() not in (".py", ".pyc")]
        for f in fs:
            q = Path(d.locate_file(f))
            if q.is_file():
                inner = f.parts[f.parts.index("licenses") + 1 :] if "licenses" in f.parts else (f.name,)
                to = lic / d.metadata["Name"] / "-".join(inner)
                to.parent.mkdir(exist_ok=True)
                shutil.copy2(q, to if to.suffix else to.with_suffix(".txt"))
        if not fs:
            missing.append(n)
            (lic / f"{d.metadata['Name']}.txt").write_text(f"{d.metadata['Name']} {d.version}\nLicence: {d.metadata.get('License-Expression') or d.metadata.get('License') or 'see the project page'}\n", "utf-8")
    for f in (ROOT / "packaging/licenses").glob("*"):
        shutil.copy2(f, lic)
    py = Path(sys.base_prefix) / "LICENSE.txt"
    if py.is_file():
        shutil.copy2(py, lic / "Python-LICENSE.txt")
    if missing:
        say("no licence file in the package, named only: " + ", ".join(missing))
    v = ",".join((VERSION.split("+")[0].split(".") + ["0"] * 4)[:4])
    (STAGE / "version.txt").write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers=({v}), prodvers=({v}), mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
kids=[StringFileInfo([StringTable('040904B0', [StringStruct('CompanyName', 'Imad Safi'), StringStruct('FileDescription', 'LaTeX Journal Editor'), StringStruct('FileVersion', '{VERSION}'),
StringStruct('ProductName', 'LaTeX Journal Editor'), StringStruct('ProductVersion', '{VERSION}'), StringStruct('LegalCopyright', 'Copyright 2026 Imad Safi. MIT licence.')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", "utf-8")


def app() -> None:
    say("program")
    stage()
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", OUT / "dist", "--workpath", OUT / "work", ROOT / "packaging/app.spec", cwd=ROOT)
    smoke(APP)


def smoke(folder: Path, tex: bool = False) -> None:
    """Start both programs without Python or TeX on the PATH."""
    say(f"start test of {folder}")
    home = OUT / "smoke-home"
    shutil.rmtree(home, ignore_errors=True)
    win = os.environ["SYSTEMROOT"]
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "SYSTEMDRIVE", "PATHEXT")}
    env |= {"PATH": f"{win}\\system32;{win}", "LJE_HOME": str(home), "LJE_SMOKE": "1", "LJE_NO_SYSTEM_TEX": "1"}
    r = subprocess.run([str(folder / "latex-journal-editor.exe"), "--version"], env=env, capture_output=True, text=True, timeout=120)
    if VERSION not in r.stdout:
        sys.exit("latex-journal-editor.exe does not start:\n" + r.stdout + r.stderr)
    r = subprocess.run([str(folder / "LaTeXJournalEditor.exe"), str(folder / "_internal/latexjournaleditor/resources/samples/ieee-journal/main.tex")], env=env, timeout=120)
    log = home / "errors.log"
    if r.returncode or log.is_file():
        sys.exit(f"LaTeXJournalEditor.exe: exit {r.returncode}\n" + (log.read_text("utf-8") if log.is_file() else ""))
    shutil.rmtree(folder / "_internal/latexjournaleditor/resources/samples/ieee-journal/.galley", ignore_errors=True)
    shutil.rmtree(home, ignore_errors=True)


def iscc() -> str:
    for p in (shutil.which("ISCC"), Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe", Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")):
        if p and Path(p).is_file():
            return str(p)
    sys.exit("Inno Setup 6 was not found")


def trimmed_tex(src: Path) -> Path:
    """The parts of a TeX Live that users need. Hard links, so nothing is copied."""
    dest = OUT / "tex"
    shutil.rmtree(dest, ignore_errors=True)
    skip = re.compile(r"^(current/(install-tl.*|tlpkg/(backups|texlive\.tlpdb\.main.*|texlive\.profile)|texmf-dist/(doc|source)|texmf-var/luatex-cache|texmf-var/tex|texmf-var/web2c/[^/]*\.log|tl-tray-menu\.exe)|_.*|user-.*|texmf-home)(/|$)")
    for d, ds, fs in os.walk(src):
        rel = Path(d).relative_to(src).as_posix()
        pre = "" if rel == "." else rel + "/"
        ds[:] = [x for x in ds if not skip.match(pre + x)]
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for f in fs:
            if skip.match(pre + f):
                continue
            a, b = Path(d) / f, dest / rel / f
            # Two files are corrected for each computer and must not change the original
            shutil.copy2(a, b) if f in ("texmf.cnf", "fonts.conf") else os.link(a, b)
    return dest


def installer(tex: Path | None = None) -> None:
    say("installer" + (" with LaTeX" if tex else ""))
    run(iscc(), "/Q", f"/DVersion={VERSION}", f"/DApp={APP}", f"/DOut={REL}", *([f"/DTex={tex}"] if tex else []), ROOT / "packaging/installer.iss")


def portable(tex: Path | None = None) -> None:
    say("portable version" + (" with LaTeX" if tex else ""))
    f = REL / f"LaTeXJournalEditor-{VERSION}{'-offline' if tex else ''}-portable.zip"
    f.unlink(missing_ok=True)
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("LaTeXJournalEditor/portable.flag", "Settings and downloads stay in the folder \"data\" next to the program.\n")
        for base, to in ((APP, "LaTeXJournalEditor"), *(((tex, "LaTeXJournalEditor/texlive"),) if tex else ())):
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    z.write(p, f"{to}/{p.relative_to(base).as_posix()}")


def python() -> None:
    say("wheel and source distribution")
    for p in REL.glob("latex_journal_editor-*"):
        p.unlink()
    for p in (ROOT / "samples").glob("*/_build"):
        shutil.rmtree(p)
    for p in (ROOT / "samples").glob("*/.galley"):
        shutil.rmtree(p)
    run(sys.executable, "-m", "build", "--no-isolation", "--outdir", REL, ROOT)
    say("release notes for PyPI are in README.md")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tex", type=Path)
    p.add_argument("--only", default="")
    a = p.parse_args()
    parts = a.only.split(",") if a.only else ["app", "installer", "portable", "python", *(["offline"] if a.tex else [])]
    REL.mkdir(parents=True, exist_ok=True)
    if "app" in parts:
        app()
    if "python" in parts:
        python()
    if "installer" in parts:
        installer()
    if "portable" in parts:
        portable()
    if "offline" in parts:
        if not a.tex:
            sys.exit("--tex is needed for the offline version")
        t = trimmed_tex(a.tex.resolve())
        installer(t)
        portable(t)
    files = sorted(f for f in REL.iterdir() if f.is_file() and f.name != "SHA256SUMS.txt")
    (REL / "SHA256SUMS.txt").write_text("".join(f"{hashlib.file_digest(open(f, 'rb'), 'sha256').hexdigest()} *{f.name}\n" for f in files))
    for f in files:
        print(f"{f.stat().st_size / 1e6:9.1f} MB  {f.name}")


if __name__ == "__main__":
    main()
