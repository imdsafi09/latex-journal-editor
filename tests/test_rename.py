"""The program was called Galley Studio at first. Nothing of the user's may get lost."""

import sys
import types
from pathlib import Path

import pytest

from latexjournaleditor.ai import providers
from latexjournaleditor.core import paths

win = pytest.mark.skipif(sys.platform != "win32", reason="the old program was for Windows only")


@pytest.fixture
def appdata(tmp_path, monkeypatch):
    monkeypatch.delenv("LJE_HOME")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "GalleyStudio"
    for f in ("settings.json", "texlive/bin/tex.exe", "recovery/texlive/a.tex"):
        (old / f).parent.mkdir(parents=True, exist_ok=True)
        (old / f).write_text(f)
    return tmp_path


@win
def test_old_settings_and_latex_move_along(appdata):
    d = paths.data_dir()
    assert d == (appdata / "LaTeXJournalEditor").resolve() and not (appdata / "GalleyStudio").exists()
    assert (d / "settings.json").read_text() == "settings.json" and (d / "texlive/bin/tex.exe").is_file()


@win
def test_old_program_still_open(appdata, monkeypatch):
    def busy(*a):
        raise PermissionError

    monkeypatch.setattr(Path, "rename", busy)
    d = paths.data_dir()
    assert (d / "settings.json").is_file() and (d / "recovery/texlive/a.tex").is_file()
    assert not (d / "texlive").exists() and (appdata / "GalleyStudio/texlive/bin/tex.exe").is_file()


@win
def test_new_settings_are_never_replaced(appdata):
    (appdata / "LaTeXJournalEditor").mkdir()
    assert not (paths.data_dir() / "settings.json").exists() and (appdata / "GalleyStudio/settings.json").is_file()


def test_old_api_key_is_found_and_deleted(monkeypatch):
    store = {("GalleyStudio", "claude"): "old"}
    monkeypatch.setitem(sys.modules, "keyring", types.SimpleNamespace(
        get_password=lambda s, p: store.get((s, p)),
        set_password=lambda s, p, k: store.update({(s, p): k}),
        delete_password=lambda s, p: store.pop((s, p)),
    ))
    assert providers.get_key("claude") == "old"
    providers.set_key("claude", "new")
    assert store == {("LaTeXJournalEditor", "claude"): "new"}
    store["GalleyStudio", "claude"] = "old"
    providers.set_key("claude", "")
    assert not store and providers.get_key("claude") == ""
