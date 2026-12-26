"""References from Crossref, RIS and Zotero. The servers are local stand-ins; nothing leaves the computer."""

import http.server
import json
import threading

import pytest

from latexjournaleditor.biblio import refs
from latexjournaleditor.biblio.bibtex import parse_bib


@pytest.fixture
def server():
    answers: dict[str, tuple[int, bytes]] = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = next((v for k, v in answers.items() if k in self.path), (404, b""))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", answers
    s.shutdown()


def test_crossref_record(server, monkeypatch):
    url, answers = server
    monkeypatch.setattr(refs, "API", url + "/works")
    answers["10.1000"] = 200, json.dumps({"message": {
        "type": "journal-article", "DOI": "10.1000/x&y", "title": ["Noise & <i>signal</i>: 50% gains"], "container-title": ["Journal of Tests"],
        "author": [{"given": "Chloé", "family": "Exemple"}, {"name": "The Sample Group"}], "issued": {"date-parts": [[2024, 3]]}, "volume": "7", "page": "1-9"}}).encode()
    e = parse_bib(refs.by_doi("https://doi.org/10.1000/x&y")).entries[0]
    assert e.type.lower() == "article" and e.get("year") == "2024" and e.get("volume") == "7"
    assert "Exemple" in e.get("author") and "Sample Group" in e.get("author")
    assert r"\&" in e.get("title") and r"50\%" in e.get("title")
    assert not e.get("publisher") and not e.get("number")  # what the record lacks is not made up


def test_unknown_doi_is_an_error_not_a_guess(server, monkeypatch):
    monkeypatch.setattr(refs, "API", server[0] + "/works")
    with pytest.raises(refs.LookupFailed):
        refs.by_doi("10.1000/none")


def test_ris():
    t = refs.ris_to_bibtex("TY  - JOUR\nAU  - Sample, Alex\nAU  - Muster, Bo\nTI  - A title\nJO  - Journal of Tests\nPY  - 2021\nVL  - 4\nSP  - 10\nEP  - 19\nDO  - 10.1/z\nER  - \n")
    e = parse_bib(t).entries[0]
    assert e.get("author") == "Sample, Alex and Muster, Bo" and e.get("year") == "2021" and e.get("pages") in ("10--19", "10-19")


def test_zotero(server, monkeypatch):
    url, answers = server
    monkeypatch.setattr(refs, "ZOTERO", url)
    assert not refs.zotero_running()
    answers["/connector/ping"] = 200, b"ok"
    answers["/api/users/0/items/top"] = 200, b"@article{a, title={T}, author={A}, journal={J}, year={2020}}"
    assert refs.zotero_running() and "@article{a" in refs.zotero_search("t")
    answers["/api/users/0/items/top"] = 403, b""
    with pytest.raises(refs.LookupFailed, match="allow other applications"):
        refs.zotero_search("t")
