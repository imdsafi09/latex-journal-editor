"""Command line: the same engines as the desktop application, for scripts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import APP_NAME, __version__


def _dist(a):
    from .texenv.detect import detect

    d = detect(getattr(a, "tex", "auto") or "auto")
    return d


def _need(a):
    d = _dist(a)
    if not d:
        sys.exit("No LaTeX distribution was found. Run: latex-journal-editor install-tex")
    return d


def _on_missing(a, dist):
    if not a.install_missing:
        return None
    from .texenv.packages import PackageManager

    return lambda files: PackageManager(dist).install_for_files(files, on_line=lambda s: print("  " + s))


def _project(path: str):
    from .project.model import Project

    p = Path(path)
    if not p.exists():
        sys.exit(f"{p} does not exist")
    return Project(p.parent, p) if p.is_file() else Project(p)


def _show(ds) -> None:
    for d in ds:
        where = f"{d.file}:{d.line}: " if d.file and d.line else f"{d.file}: " if d.file else ""
        print(f"{d.severity.value:8}{where}{d.message}" + (f"\n        {d.hint}" if d.hint else ""))


def build(a) -> int:
    from .build.engine import Builder

    proj, dist = _project(a.project), _need(a)
    if not proj.main:
        sys.exit("No main .tex file was found")
    r = Builder(proj, dist, timeout=a.timeout, on_line=(lambda s: print("  " + s)) if a.verbose else None, on_missing=_on_missing(a, dist)).build(a.force)
    _show(r.diagnostics if a.verbose else r.errors)
    print(f"{'OK' if r.ok else 'FAILED'}: {r.engine}, {r.passes} passes, {r.pages} pages, {r.seconds:.1f} s" + (f"\n{r.pdf}" if r.ok else ""))
    return 0 if r.ok else 1


def _template(name: str) -> tuple[Path, Path | None]:
    from .templates.catalog import BY_ID
    from .templates.library import Library

    if Path(name).exists():
        return Path(name), None
    lib = Library()
    if name not in BY_ID and not lib.latest(name):
        sys.exit(f"{name} is neither a file nor a known template. Run: latex-journal-editor templates")
    root, sample = lib.directory(name)
    return root, Path(sample) if sample else None


def convert(a) -> int:
    from .convert.engine import Converter, as_json

    root, sample = _template(a.template)
    dist = _need(a) if not a.no_build else _dist(a)
    c = Converter(Path(a.manuscript), root, dist, sample=Path(a.sample) if a.sample else sample, main=a.main,
                  progress=lambda m, i, n: print(f"[{i}/{n}] {m}"), on_missing=_on_missing(a, dist) if dist else None)
    try:
        plan = c.analyse()
        for s in a.skip or []:
            for i in plan.items:
                if i.id == s and i.optional:
                    i.enabled = False
        if a.plan:
            for i in plan.items:
                print(f"{'?' if i.review else '-'} [{i.area}] {i.text}" + (f"  ({i.id}, optional)" if i.optional else ""))
            return 0
        out = Path(a.output or f"{Path(a.manuscript).resolve().stem}-{c.pr.cls}")
        r = c.convert(out, build=not a.no_build)
        if a.json:
            print(as_json(r))
        else:
            for ck in r.integrity.checks:
                print(f"{'ok   ' if ck.ok else 'CHECK'} {ck.name}" + (f" ({ck.before} before, {ck.after} now: {ck.note})" if ck.result == "explained" else ""))
            for x in r.review:
                print("review: " + x)
            if r.build:
                print("build: " + (f"{r.build.pages} pages" if r.build.ok else "failed"))
                _show(r.build.errors)
            print(f"project: {r.out}\nreport:  {r.report}\nzip:     {r.zip}")
            print("original unchanged" if r.source_intact else "WARNING: the original files changed during the conversion")
        return 0 if r.integrity.ok and r.source_intact and (r.build is None or r.build.ok) else 1
    finally:
        c.cleanup()


def check(a) -> int:
    from .compliance.checker import Limits, report_html
    from .compliance.checker import check as run

    proj, dist = _project(a.project), _dist(a)
    tpl, sample = _template(a.template) if a.template else (None, None)
    c = run(proj, dist.find if dist else (lambda n: None), None, tpl, str(sample) if sample else "", Limits(a.max_pages, a.max_words, a.max_abstract))
    if a.report:
        Path(a.report).write_text(report_html(c, proj.root.name), "utf-8")
        print(a.report)
    if a.json:
        print(json.dumps({"class": c.cls, "stats": c.stats, "findings": [d.to_dict() for d in c.findings]}, indent=1, ensure_ascii=False, default=str))
    else:
        _show(c.findings)
    from .core.diagnostics import Severity

    return 1 if c.count(Severity.ERROR) else 0


def pack(a) -> int:
    from .project.archive import export_submission

    names, problems = export_submission(_project(a.project), Path(a.output), not a.no_bbl)
    print("\n".join(names))
    for p in problems:
        print("warning: " + p, file=sys.stderr)
    return 1 if problems else 0


def install_tex(a) -> int:
    from .core import paths
    from .texenv import provision

    root = Path(a.dir) if a.dir else paths.private_texlive()
    if why := provision.check_target(root, a.scheme):
        sys.exit(why)
    print(f"This installs TeX Live ({a.scheme}) in {root}: {provision.SIZES[a.scheme]}.")
    if not a.yes and input("Continue? [y/N] ").strip().lower() != "y":
        return 1
    d = provision.install(a.scheme, root, progress=lambda m, f: print((f"{f * 100:5.1f}% " if f >= 0 else "       ") + m))
    print(f"Ready: {d.name}")
    return 0


def templates(a) -> int:
    from .templates.catalog import CATALOG
    from .templates.library import Library

    lib = Library()
    if a.download:
        s = lib.download(a.download)
        print(f"{s.name} {s.version}: {s.path}")
        return 0
    if a.add:
        s = lib.add(Path(a.add), a.name or Path(a.add).stem)
        print(f"{s.id}: {s.path}")
        return 0
    for e in CATALOG:
        have = lib.latest(e.id)
        print(f"{e.id:16}{e.name:52}{'installed ' + have.version if have else 'download' if e.ctan else 'starter' if e.skeleton else 'import from ' + e.url}")
    known = {e.id for e in CATALOG}
    for s in lib.stored():
        if s.id not in known:
            print(f"{s.id:16}{s.name:52}own, {s.version}")
    return 0


def doctor(a) -> int:
    from .core import paths
    from .texenv.detect import private, system

    print(f"{APP_NAME} {__version__}\nData: {paths.data_dir()}")
    ds = [d for d in [private(), *system()] if d]
    for d in ds:
        print(f"{d.name}: {d.bindir}")
        print("  " + ", ".join(f"{k}{'' if v else ' MISSING'}" for k, v in d.tools().items()))
    if not ds:
        print("No LaTeX distribution. Run: latex-journal-editor install-tex")
    return 0 if ds else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser("latex-journal-editor", description="LaTeX editor and journal manuscript converter. Without a command the desktop application starts.")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    s = p.add_subparsers(dest="cmd", metavar="command")

    def cmd(name, fn, help, tex=False):
        q = s.add_parser(name, help=help, description=help)
        q.set_defaults(fn=fn)
        if tex:
            q.add_argument("--tex", default="auto", help="auto, private, texlive or miktex")
        return q

    q = cmd("build", build, "Compile a project to PDF", True)
    q.add_argument("project")
    q.add_argument("--force", action="store_true", help="build even if nothing changed")
    q.add_argument("--install-missing", action="store_true", help="install missing LaTeX packages")
    q.add_argument("--timeout", type=float, default=240)
    q.add_argument("-v", "--verbose", action="store_true")
    q = cmd("convert", convert, "Convert a manuscript to another journal template. The original is never changed.", True)
    q.add_argument("manuscript", help="folder, ZIP or .tex file")
    q.add_argument("template", help="template id, or a folder, ZIP or class file")
    q.add_argument("-o", "--output", default="")
    q.add_argument("--main", default="", help="main .tex file inside the manuscript")
    q.add_argument("--sample", default="", help="sample .tex file inside the template")
    q.add_argument("--plan", action="store_true", help="only show what would be done")
    q.add_argument("--skip", action="append", metavar="ID", help="switch off an optional step of the plan")
    q.add_argument("--no-build", action="store_true")
    q.add_argument("--install-missing", action="store_true")
    q.add_argument("--json", action="store_true")
    q = cmd("check", check, "Check a manuscript before submission", True)
    q.add_argument("project")
    q.add_argument("--template", default="")
    q.add_argument("--max-pages", type=int, default=0)
    q.add_argument("--max-words", type=int, default=0)
    q.add_argument("--max-abstract", type=int, default=0)
    q.add_argument("--report", default="", metavar="FILE.html")
    q.add_argument("--json", action="store_true")
    q = cmd("pack", pack, "Make a submission ZIP with only the files the manuscript needs")
    q.add_argument("project")
    q.add_argument("output")
    q.add_argument("--no-bbl", action="store_true")
    q = cmd("install-tex", install_tex, "Install a private TeX Live for the application")
    q.add_argument("--scheme", choices=["compact", "publishing"], default="compact")
    q.add_argument("--dir", default="")
    q.add_argument("-y", "--yes", action="store_true")
    q = cmd("templates", templates, "List, download or add journal templates")
    q.add_argument("--download", metavar="ID")
    q.add_argument("--add", metavar="PATH")
    q.add_argument("--name", default="")
    cmd("doctor", doctor, "Show which LaTeX tools were found")
    q = cmd("open", None, "Start the desktop application")
    q.add_argument("path", nargs="?")
    return p


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] == "open" or len(argv) == 1 and Path(argv[0]).exists():
        from .app import main as gui

        return gui([a for a in argv if a != "open"])
    a = parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except KeyboardInterrupt:
        return 130
    except (RuntimeError, ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
