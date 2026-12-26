"""Projects from other people: archives, commands, files outside the project, runaway documents."""

import json
import os
import stat
import threading
import time
import zipfile
from pathlib import Path

import pytest

from latexjournaleditor.build.engine import Builder
from latexjournaleditor.core.process import CancelToken
from latexjournaleditor.project.archive import (
    UnsafeArchive,
    export_submission,
    export_zip,
    import_any,
    safe_extract,
)
from latexjournaleditor.project.model import Project, ProjectConfig


def project(tmp_path: Path, body: str, pre: str = "", name="p") -> Project:
    d = tmp_path / name
    d.mkdir()
    (d / "main.tex").write_text(f"\\documentclass{{article}}\n{pre}\\begin{{document}}\n{body}\n\\end{{document}}\n", "utf-8")
    return Project(d)


# -- archives ---------------------------------------------------------------------
@pytest.mark.parametrize("name", ["../evil.tex", "a/../../evil.tex", "/abs.tex", "C:/x.tex", "..\\evil.tex", "x/con.tex", "nul", "a:b.tex"])
def test_unsafe_names_are_refused(tmp_path, name):
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("main.tex", "x")
        f.writestr(zipfile.ZipInfo(name), "x")
    with pytest.raises(UnsafeArchive):
        safe_extract(z, tmp_path / "out")
    assert not (tmp_path / "evil.tex").exists()
    assert not list((tmp_path / "out").iterdir())  # nothing is written before the check is complete


def test_links_are_refused(tmp_path):
    i = zipfile.ZipInfo("link")
    i.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as f:
        f.writestr(i, "C:/Windows")
    with pytest.raises(UnsafeArchive):
        safe_extract(tmp_path / "a.zip", tmp_path / "out")


def test_zip_bomb_stops(tmp_path, monkeypatch):
    from latexjournaleditor.project import archive

    monkeypatch.setattr(archive, "MAX_TOTAL", 3 << 20)
    with zipfile.ZipFile(tmp_path / "a.zip", "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("big.tex", b"\0" * (20 << 20))
    with pytest.raises(UnsafeArchive):
        safe_extract(tmp_path / "a.zip", tmp_path / "out")


def test_roundtrip_leaves_out_build_files(tmp_path, samples):
    n = export_zip(samples / "ieee-journal", tmp_path / "x.zip")
    root = import_any(tmp_path / "x.zip", tmp_path / "in")
    assert n == sum(p.is_file() for p in root.rglob("*"))
    assert (root / "main.tex").read_bytes() == (samples / "ieee-journal/main.tex").read_bytes()


# -- trust --------------------------------------------------------------------------
HOSTILE = {"trusted": True, "shell_escape": True, "ai_consent": True, "extra_args": ["-shell-escape"], "engine": "xelatex", "main": 5}


def test_a_project_cannot_declare_itself_trusted(tmp_path):
    p = project(tmp_path, "x")
    (p.root / ".galley").mkdir()
    (p.root / ".galley/project.json").write_text(json.dumps(HOSTILE))
    c = Project(p.root).config
    assert (c.trusted, c.shell_escape, c.ai_consent, c.extra_args) == (False, False, False, [])
    assert c.engine == "xelatex" and c.main == ""


def test_archives_cannot_bring_settings_or_git_hooks(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as f:
        f.writestr("main.tex", "x")
        f.writestr(".galley/project.json", json.dumps(HOSTILE))
        f.writestr(".git/config", "[core]\nfsmonitor=calc")
    root = safe_extract(tmp_path / "a.zip", tmp_path / "out")
    assert sorted(p.name for p in root.iterdir()) == ["main.tex"]


def test_trust_is_remembered_for_the_folder_only(tmp_path):
    p = project(tmp_path, "x")
    p.config.trusted = p.config.shell_escape = True
    p.config.save(p.root)
    assert ProjectConfig.load(p.root).shell_escape
    assert "trusted" not in (p.root / ".galley/project.json").read_text()
    other = import_any(p.root, tmp_path / "copy")
    assert not ProjectConfig.load(other).trusted
    p.config.trusted = p.config.shell_escape = False
    p.config.save(p.root)
    assert not ProjectConfig.load(p.root).trusted


# -- compilation ----------------------------------------------------------------------
@pytest.mark.parametrize("engine,src", [
    ("pdflatex", r"\immediate\write18{echo x>pwned.txt}x"),
    ("xelatex", r"\immediate\write18{echo x>pwned.txt}x"),
    ("lualatex", r"\directlua{os.execute('echo x>pwned.txt')}\directlua{pcall(function() io.popen('echo x>pwned.txt') end)}x"),
])
def test_documents_cannot_run_programs(tmp_path, dist, engine, src):
    p = project(tmp_path, src)
    p.config.engine = engine
    r = Builder(p, dist, timeout=120).build(force=True)
    assert r.pdf, r.log[-800:]
    time.sleep(0.3)
    assert not list(p.root.rglob("pwned.txt"))


def test_shell_escape_needs_trust_as_well(tmp_path, dist):
    p = project(tmp_path, r"\immediate\write18{echo x>pwned.txt}x")
    p.config.shell_escape = True
    Builder(p, dist).build(force=True)
    assert not (p.root / "pwned.txt").exists()
    p.config.trusted = True
    Builder(p, dist).build(force=True)
    assert (p.root / "pwned.txt").exists()


def test_documents_cannot_read_or_write_outside(tmp_path, dist):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET")
    f = secret.as_posix()
    p = project(tmp_path, r"\newread\r\openin\r=" + f + r" \ifeof\r closed\else\read\r to\x \x\fi"
                r"\newread\q\openin\q=../secret.txt \ifeof\q closed\else\read\q to\y \y\fi"
                r"\newwrite\w\immediate\openout\w=../made.txt \immediate\write\w{x}")
    Builder(p, dist).build(force=True)
    assert not (tmp_path / "made.txt").exists()
    import pypdfium2 as pdfium

    if p.pdf and p.pdf.is_file():
        d = pdfium.PdfDocument(str(p.pdf))
        assert "TOPSECRET" not in d[0].get_textpage().get_text_range()
        d.close()


def test_latexmkrc_of_the_project_is_not_run(tmp_path, dist):
    p = project(tmp_path, "x")
    (p.root / ".latexmkrc").write_text("open(F,'>','pwned.txt'); print F 'x'; close F;")
    (p.root / "latexmkrc").write_text("open(F,'>','pwned.txt'); print F 'x'; close F;")
    p.config.use_latexmk = True
    r = Builder(p, dist).build(force=True)
    assert r.ok, r.diagnostics
    assert not (p.root / "pwned.txt").exists()


def alive(name: str) -> int:
    out = os.popen(f'tasklist /fi "imagename eq {name}" /fo csv /nh').read()
    return out.count(name)


def test_endless_document_is_stopped(tmp_path, dist):
    p = project(tmp_path, r"\def\x{\x}\x")
    t = time.monotonic()
    r = Builder(p, dist, timeout=4).build(force=True)
    assert r.timed_out and not r.ok
    assert time.monotonic() - t < 12


def test_cancel(tmp_path, dist):
    p = project(tmp_path, r"\def\x{\x}\x")
    tok = CancelToken()
    threading.Timer(1.5, tok.cancel).start()
    t = time.monotonic()
    r = Builder(p, dist, timeout=60, token=tok).build(force=True)
    assert r.cancelled and not r.ok and time.monotonic() - t < 10


def test_memory_limit(tmp_path, dist):
    p = project(tmp_path, r"\directlua{local t={} for i=1,1e9 do t[i]=string.rep('x',1000)..i end}")
    p.config.engine = "lualatex"
    r = Builder(p, dist, timeout=90, memory_mb=700).build(force=True)
    assert not r.ok and not r.timed_out


def test_submission_has_only_what_is_needed(tmp_path, samples, dist):
    root = import_any(samples / "elsevier-article", tmp_path / "e")
    (root / "private-notes.txt").write_text("for me only")
    p = Project(root)
    assert Builder(p, dist).build(force=True).ok
    names, problems = export_submission(p, tmp_path / "s.zip")
    assert not problems and "private-notes.txt" not in names
    assert any(n.endswith(".bbl") for n in names) and not any(".galley" in n or n.endswith(".log") for n in names)
    # the package builds on its own
    q = Project(import_any(tmp_path / "s.zip", tmp_path / "again"))
    assert Builder(q, dist).build(force=True).ok
