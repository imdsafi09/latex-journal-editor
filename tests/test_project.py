"""Versions, recovery, review, Git and files on disk."""

import pytest

from latexjournaleditor.core.fsutil import read_text_format, write_text
from latexjournaleditor.latex.edits import apply
from latexjournaleditor.project.git import Git
from latexjournaleditor.project.history import History, Recovery, word_diff
from latexjournaleditor.project.review import Review


@pytest.fixture
def root(tmp_path):
    (tmp_path / "main.tex").write_text("one two three\n", "utf-8")
    (tmp_path / "a.bib").write_text("@misc{a}", "utf-8")
    return tmp_path


def test_history_take_change_restore(root):
    h = History(root)
    a = h.take("first", "manual")
    assert h.take() is None  # nothing changed
    (root / "main.tex").write_text("one 2 three\n", "utf-8")
    (root / "new.tex").write_text("n", "utf-8")
    (root / "a.bib").unlink()
    assert h.changes(a) == [("a.bib", "removed"), ("main.tex", "changed"), ("new.tex", "added")]
    assert sorted(h.restore(a)) == ["a.bib", "main.tex"]
    assert (root / "main.tex").read_text() == "one two three\n" and (root / "new.tex").exists()
    before = h.list()[0]
    assert before.kind == "before" and h.read(before.id, "main.tex") == (root / "main.tex").read_bytes().replace(b"two", b"2")


def test_history_prune_keeps_named_versions(root):
    h = History(root)
    h.take("named", "manual")
    for i in range(6):
        (root / "main.tex").write_text(str(i))
        h.take()
    h.prune(2)
    assert [s.name for s in h.list()].count("named") == 1 and len(h.list()) == 3
    assert h.read(h.list()[-1].id, "a.bib") == b"@misc{a}"


def test_recovery(root, tmp_path):
    r = Recovery(tmp_path / "rec")
    r.store(root / "main.tex", "unsaved ä")
    assert Recovery(tmp_path / "rec").pending()[0][2] == "unsaved ä"
    (root / "main.tex").write_text("unsaved ä", "utf-8")
    assert r.pending() == []  # saved meanwhile
    r.store(root / "main.tex", "x")
    r.clear(root / "main.tex")
    assert r.pending() == []
    (tmp_path / "rec/broken.json").write_text("{")
    assert r.pending() == []


def test_track_changes_accept_and_reject(root):
    old = "The cat sat on the mat.\nSecond line stays.\n"
    new = "The dog sat on the red mat.\nSecond line stays.\n"
    r = Review(root)
    r.start({"main.tex": old})
    hs = r.changes("main.tex", new)
    assert [(h.old.strip(), h.new.strip()) for h in hs] == [("cat", "dog"), ("", "red")]
    assert apply(new, [r.reject(h) for h in hs]) == old
    r.accept("main.tex", hs[0])
    assert [h.new.strip() for h in Review(root).changes("main.tex", new)] == ["red"]
    assert "\\deleted{cat}" not in r.marked("main.tex", new) and "red" in r.marked("main.tex", new)


def test_word_diff_rebuilds_both_sides():
    a, b = "a b c\n\nx \\alpha y\n" * 20, "a B c\n\nx \\beta y\nnew\n" * 20
    hs = word_diff(a, b)
    out, i = "", 0
    for h in hs:
        assert a[h.a0 : h.a1] == h.old and b[h.b0 : h.b1] == h.new
        out += a[i : h.a0] + h.new
        i = h.a1
    assert out + a[i:] == b


def test_comments_follow_the_text(root):
    r = Review(root)
    t = "Alpha beta gamma delta."
    c = r.add("main.tex", t, 6, 10, "why?")
    moved = "New first sentence. " + t
    assert moved[slice(*c.locate(moved))] == "beta"
    assert Review(root).comments[0].text == "why?"


def test_git(root):
    g = Git(root)
    if not g.available:
        pytest.skip("no git")
    g.init()
    g.run("config", "user.email", "t@example.org")
    g.run("config", "user.name", "T")
    g.commit("first")
    assert g.log()[0][3] == "first" and not g.status()
    (root / "main.tex").write_text("changed\n")
    assert g.status() and "+changed" in g.diff() and g.show("HEAD", "main.tex").startswith("one two")
    assert not any(".galley" in f for _, f in g.status())


@pytest.mark.parametrize("data", [b"\xef\xbb\xbfa\r\nb\r\n", b"caf\xe9\nx\n", "é\n".encode(), b"a\nb"])
def test_encoding_and_line_ends_survive(tmp_path, data):
    p = tmp_path / "x.tex"
    p.write_bytes(data)
    t, fmt = read_text_format(p)
    write_text(p, t, fmt)
    assert p.read_bytes() == data
