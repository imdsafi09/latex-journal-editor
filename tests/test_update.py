import hashlib

import pytest

from latexjournaleditor.update import updates


def rel(tmp_path, sums):
    (tmp_path / "LaTeXJournalEditor-9.0.0-setup.exe").write_bytes(b"MZ fake")
    (tmp_path / "SHA256SUMS.txt").write_text(sums)
    return updates.parse_release({"tag_name": "v9.0.0", "assets": [{"name": n, "browser_download_url": (tmp_path / n).as_uri()} for n in ("LaTeXJournalEditor-9.0.0-setup.exe", "SHA256SUMS.txt")]})


def test_versions():
    assert updates.key("0.10.0") > updates.key("0.9.9")


def test_checksum_ok(tmp_path):
    f = updates.download(rel(tmp_path, f"{hashlib.sha256(b'MZ fake').hexdigest()} *LaTeXJournalEditor-9.0.0-setup.exe\n"))
    assert f.read_bytes() == b"MZ fake"


@pytest.mark.parametrize("sums", ["0" * 64 + " *LaTeXJournalEditor-9.0.0-setup.exe\n", "", "abc *other.exe\n"])
def test_bad_checksum_is_refused(tmp_path, sums):
    with pytest.raises(RuntimeError):
        updates.download(rel(tmp_path, sums))
