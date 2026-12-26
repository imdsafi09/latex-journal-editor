"""The package manager and the private TeX Live, on a small stand-in tree. Nothing is downloaded."""

import pytest

from latexjournaleditor.core.diagnostics import Severity
from latexjournaleditor.latex.parser import parse
from latexjournaleditor.texenv import packages as pk
from latexjournaleditor.texenv.detect import Distribution, settle


def codes(src):
    return {(d.code, d.severity) for d in pk.check(parse("\\documentclass{article}\n" + src))}


@pytest.mark.parametrize("src,code,sev", [
    (r"\usepackage{subfig}\usepackage{subcaption}", "package-conflict", Severity.ERROR),
    (r"\usepackage{cite}\usepackage[numbers]{natbib}", "package-conflict", Severity.ERROR),
    (r"\usepackage{xcolor}\usepackage[table]{xcolor}", "option-clash", Severity.ERROR),
    (r"\usepackage{cleveref}\usepackage{hyperref}", "package-order", Severity.WARNING),
    (r"\usepackage{epsfig}", "obsolete-package", Severity.INFO),
    (r"\begin{document}{\bf x}\end{document}", "obsolete-command", Severity.INFO),
])
def test_conflicts(src, code, sev):
    assert (code, sev) in codes(src)


def test_a_clean_preamble_has_no_findings():
    assert not codes(r"\usepackage{amsmath}\usepackage{natbib}\usepackage{hyperref}\usepackage{cleveref}")


@pytest.fixture
def tree(tmp_path):
    top = tmp_path / "current"
    for d in ("bin/windows", "tlpkg/backups", "texmf-var/fonts/conf"):
        (top / d).mkdir(parents=True)
    (top / "tlpkg/texlive.tlpdb").write_text("name natbib\ncategory Package\nrevision 100\n\nname natbib.windows\nrevision 100\n\nname cite\nrevision 7\n")
    for f in ("natbib.r90.tar.xz", "natbib.r80.tar.xz", "other.txt"):
        (top / "tlpkg/backups" / f).write_text("")
    return top


def test_recorded_versions_show_changes(tree):
    d = Distribution("texlive", tree / "bin/windows")
    rec = pk.lock(d, ["natbib", "cite", "nothere"])
    assert rec == {"natbib": "100", "cite": "7"}
    assert pk.version_changes(d, rec) == {}
    db = tree / "tlpkg/texlive.tlpdb"
    db.write_text(db.read_text().replace("revision 7", "revision 8").replace("name natbib\n", "name gone\n"))
    assert pk.version_changes(d, rec) == {"natbib": "not installed", "cite": "8"}


def test_older_versions_are_listed(tree):
    assert pk.PackageManager(Distribution("texlive", tree / "bin/windows")).backups() == {"natbib": ["80", "90"]}


def test_a_moved_tree_corrects_its_paths(tree):
    """The offline installer and the portable version put TeX Live into another folder."""
    fonts, cnf = tree / "texmf-var/fonts/conf/fonts.conf", tree / "texmf.cnf"
    fonts.write_text("<dir>C:/WINDOWS/fonts</dir>\n<dir>E:/old place/current/texmf-dist/fonts/opentype</dir>\n")
    cnf.write_text("TEXMFHOME = C:/Users/Ann Example/old/texmf-home\nOSFONTDIR = $SystemRoot/fonts//\n")
    assert settle(tree)
    assert f"<dir>{tree.as_posix()}/texmf-dist/fonts/opentype</dir>" in fonts.read_text() and "C:/WINDOWS/fonts" in fonts.read_text()
    assert cnf.read_text() == "TEXMFHOME = $SELFAUTOPARENT/../texmf-home\nOSFONTDIR = $SystemRoot/fonts//\n"
    assert not settle(tree)


def test_repository_in_a_folder_with_a_space():
    """tlmgr splits the value at spaces, so C:/Users/Ann Example needs another form."""
    from pathlib import Path

    assert pk.repo_arg(Path("C:/a/b")) == "C:/a/b"
    assert pk.repo_arg(Path("C:/Ann Ex%/b")) == "C:/Ann%20Ex%25/b#main C:/Ann%20Ex%25/b#same"


def test_rollback_needs_a_saved_version(tree):
    with pytest.raises(pk.PackageError, match="no saved version"):
        pk.PackageManager(Distribution("texlive", tree / "bin/windows")).rollback("natbib", "12")


def test_servers_with_an_old_state_are_not_used():
    from latexjournaleditor.texenv.provision import newest_first

    day = 86400
    assert newest_first([(9e6, "fast-old", 1 * day), (5e6, "a", 3 * day), (2e6, "b", 3 * day - 60), (1e6, "a", 3 * day)]) == ["a", "b"]
    assert newest_first([(9e6, "fast-old", 1 * day), (5e3, "slow", 3 * day)]) == ["slow", "fast-old"]
    assert newest_first([(9e6, "x", 0), (1e6, "y", 0)]) == ["x", "y"]
    assert newest_first([]) == []


@pytest.mark.parametrize("action", ["install", "update"])
def test_an_old_tlmgr_is_updated_first(tree, monkeypatch, action):
    """A LaTeX from the offline installer is older than the server. tlmgr then refuses everything until it has updated itself."""
    from types import SimpleNamespace as NS

    db = tree / "tlpkg/texlive.tlpdb"
    db.write_text(db.read_text() + "\nname texlive.infra\nrevision 50\n")
    pm, calls = pk.PackageManager(Distribution("texlive", tree / "bin/windows")), []
    server = {n: NS(name=n, revision=r) for n, r in (("placeins", "5"), ("natbib", "200"), ("texlive.infra", "60"))}
    pm.ix = NS(db=server, dir=tree, refresh=lambda *a, **k: None, fetch=lambda *a, **k: None, clean=lambda: None,
               missing=lambda names, have: [server[n] for n in names if n not in have])

    def tl(*args, **k):
        calls.append(args)
        s = db.read_text()
        if "--self" in args:
            s = s.replace("revision 50", "revision 60")
        elif "revision 50" in s:
            return NS(output="tlmgr itself needs to be updated", cancelled=False, ok=False)
        elif args[0] == "install":
            s += "\nname placeins\nrevision 5\n"
        else:
            s = s.replace("name natbib\ncategory Package\nrevision 100", "name natbib\ncategory Package\nrevision 200")
        db.write_text(s)
        return NS(output="", cancelled=False, ok=True)

    monkeypatch.setattr(pm, "_tl", tl)
    if action == "install":
        assert pm.install(["placeins"]) == ["placeins"]
    else:
        pm.update(["natbib"])
    assert "--self" in calls[0] and len(calls) == 2
