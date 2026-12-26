"""Reference tools: look-up, import, checks. Metadata always comes from a source, never from guesses."""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

from ..core.diagnostics import Diagnostic, Severity
from ..latex.parser import to_plain
from .bibtex import BibFile, Entry, clean_doi, format_entry

API = "https://api.crossref.org/works"


class LookupFailed(RuntimeError):
    pass


def _json(url: str, mailto: str = "", timeout: float = 20) -> dict:
    ua = "LaTeXJournalEditor/0.1" + (f" (mailto:{mailto})" if mailto else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise LookupFailed("Crossref does not know this DOI" if e.code == 404 else f"Crossref answered with error {e.code}") from e
    except (OSError, ValueError) as e:
        raise LookupFailed(f"Crossref could not be reached: {e}") from e


_TYPES = {"journal-article": "article", "proceedings-article": "inproceedings", "book": "book", "monograph": "book", "book-chapter": "incollection", "report": "techreport", "dissertation": "phdthesis",
          "posted-content": "misc", "dataset": "misc", "edited-book": "book", "reference-book": "book"}


def _tex(s: str) -> str:
    s = re.sub(r"</?(?:i|b|sub|sup|scp|jats:\w+|mml:\w+)[^>]*>", "", s)
    s = " ".join(s.split())
    return re.sub(r"(?<!\\)([&%#_])", r"\\\1", s)


def from_crossref(w: dict) -> tuple[str, dict[str, str]]:
    """(type, fields) with only what the Crossref record contains."""
    f: dict[str, str] = {}

    def names(key: str) -> str:
        out = []
        for a in w.get(key, []):
            if a.get("family"):
                out.append(f"{a['family']}, {a['given']}" if a.get("given") else a["family"])
            elif a.get("name"):
                out.append("{" + a["name"] + "}")
        return _tex(" and ".join(out))

    kind = _TYPES.get(w.get("type", ""), "misc")
    f["author"], f["editor"] = names("author"), names("editor")
    f["title"] = _tex(" ".join(w.get("title", [])[:1] + w.get("subtitle", [])[:1])) if not w.get("subtitle") else _tex(f"{w['title'][0]}: {w['subtitle'][0]}") if w.get("title") else ""
    box = _tex((w.get("container-title") or [""])[0])
    f["booktitle" if kind in ("inproceedings", "incollection") else "journal" if kind == "article" else "series"] = box
    date = next((w[k]["date-parts"][0] for k in ("published-print", "issued", "published-online", "created") if w.get(k, {}).get("date-parts", [[None]])[0][0]), [])
    f["year"] = str(date[0]) if date else ""
    f["volume"], f["number"] = str(w.get("volume", "")), str(w.get("issue", ""))
    f["pages"] = re.sub(r"(?<=\w)-(?=\w)", "--", w.get("page", "")) or str(w.get("article-number", ""))
    if kind != "article":
        f["publisher"] = _tex(w.get("publisher", ""))
    f["doi"] = w.get("DOI", "")
    return kind, {k: v for k, v in f.items() if v}


def make_key(fields: dict[str, str], taken: set[str]) -> str:
    first = fields.get("author", "").split(" and ")[0].split(",")[0]
    base = _ascii(first) or _ascii(fields.get("title", "")) or "ref"
    word = next((_ascii(x) for x in to_plain(fields.get("title", "")).split() if len(x) > 3), "")
    key = f"{base}{fields.get('year', '')}{word}".lower()
    k, i = key, 0
    while k in taken:
        k = key + chr(97 + i % 26) * (1 + i // 26)
        i += 1
    return k


def _ascii(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", unicodedata.normalize("NFKD", to_plain(s)))


def by_doi(doi: str, taken: set[str] = frozenset(), mailto: str = "") -> str:
    """BibTeX entry for a DOI, from Crossref."""
    d = clean_doi(doi)
    if not d:
        raise LookupFailed("This is not a DOI. A DOI starts with 10.")
    kind, f = from_crossref(_json(f"{API}/{urllib.parse.quote(d, safe='')}", mailto)["message"])
    return format_entry(kind, make_key(f, set(taken)), f)


def search(query: str, rows: int = 8, mailto: str = "") -> list[tuple[str, dict[str, str]]]:
    q = urllib.parse.urlencode({"query.bibliographic": query, "rows": rows, "select": "DOI,title,subtitle,author,container-title,issued,volume,issue,page,type,publisher,editor"})
    return [from_crossref(w) for w in _json(f"{API}?{q}", mailto)["message"]["items"]]


# -- RIS ----------------------------------------------------------------------
_RIS = {"JOUR": "article", "CONF": "inproceedings", "CPAPER": "inproceedings", "BOOK": "book", "CHAP": "incollection", "RPRT": "techreport", "THES": "phdthesis"}


def ris_to_bibtex(text: str, taken: set[str] = frozenset()) -> str:
    out, taken = [], set(taken)
    for rec in re.split(r"^ER\s*-.*$", text, flags=re.M):
        t: dict[str, list[str]] = defaultdict(list)
        for m in re.finditer(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", rec, re.M):
            if m[2].strip():
                t[m[1]].append(m[2].strip())
        if "TY" not in t:
            continue
        kind = _RIS.get(t["TY"][0], "misc")
        one = lambda *k: next((t[x][0] for x in k if t.get(x)), "")
        f = {"author": _tex(" and ".join(t["AU"] or t["A1"])), "editor": _tex(" and ".join(t["ED"] or t["A2"] if kind != "article" else [])), "title": _tex(one("TI", "T1")),
             "journal" if kind == "article" else "booktitle": _tex(one("JO", "JF", "T2", "JA", "BT")), "volume": one("VL"), "number": one("IS"), "publisher": _tex(one("PB")), "doi": clean_doi(one("DO")), "url": one("UR")}
        y = re.search(r"\d{4}", one("PY", "Y1", "DA"))
        f["year"] = y[0] if y else ""
        sp, ep = one("SP"), one("EP")
        f["pages"] = f"{sp}--{ep}" if sp and ep and "-" not in sp else re.sub(r"(?<=\w)-(?=\w)", "--", sp)
        if f["doi"] and "doi.org" in f["url"]:
            f["url"] = ""
        f = {k: v for k, v in f.items() if v}
        key = make_key(f, taken)
        taken.add(key)
        out.append(format_entry(kind, key, f))
    return "\n".join(out)


# -- Zotero --------------------------------------------------------------------
ZOTERO = "http://127.0.0.1:23119"


def zotero_running() -> bool:
    try:
        with urllib.request.urlopen(f"{ZOTERO}/connector/ping", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def zotero_search(query: str = "", limit: int = 100) -> str:
    """BibTeX from the user's own Zotero (local API, Zotero 7)."""
    q = urllib.parse.urlencode({"q": query, "format": "bibtex", "limit": limit, "itemType": "-attachment || note"} if query else {"format": "bibtex", "limit": limit})
    try:
        with urllib.request.urlopen(f"{ZOTERO}/api/users/0/items/top?{q}", timeout=20) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise LookupFailed("Zotero refuses local access. In Zotero open Settings, Advanced, and allow other applications to communicate with Zotero.") from e
        raise LookupFailed(f"Zotero answered with error {e.code}") from e
    except OSError as e:
        raise LookupFailed("Zotero is not running on this computer") from e


# -- checks ---------------------------------------------------------------------
REQUIRED = {
    "article": ["author", "title", "journal|journaltitle", "year|date"], "inproceedings": ["author", "title", "booktitle", "year|date"], "book": ["author|editor", "title", "publisher", "year|date"],
    "incollection": ["author", "title", "booktitle", "publisher", "year|date"], "phdthesis": ["author", "title", "school|institution", "year|date"], "mastersthesis": ["author", "title", "school|institution", "year|date"],
    "techreport": ["author", "title", "institution", "year|date"], "misc": ["title"], "online": ["title", "url"], "conference": ["author", "title", "booktitle", "year|date"],
}


def validate(b: BibFile, file: str = "") -> list[Diagnostic]:
    out = []
    line = lambda pos: b.text.count("\n", 0, pos) + 1

    def add(sev: Severity, msg: str, pos: int, code: str, **d) -> None:
        out.append(Diagnostic(sev, msg, file, line(pos), code, "bibliography", data=d))

    for msg, pos in b.issues:
        add(Severity.ERROR, msg, pos, "bib-syntax")
    seen: dict[str, Entry] = {}
    for e in b.entries:
        if e.key.lower() in seen:
            add(Severity.ERROR, f"The key {e.key} is used twice", e.start, "duplicate-key", key=e.key)
        seen.setdefault(e.key.lower(), e)
        need = REQUIRED.get(e.type.lower())
        if need is None and e.type.lower() not in ("unpublished", "manual", "proceedings", "booklet", "inbook", "report", "thesis", "software", "dataset", "patent", "standard", "electronic"):
            add(Severity.WARNING, f"{e.key}: unknown entry type @{e.type}", e.start, "bib-type", key=e.key)
        for r in need or []:
            if not any(e.get(x).strip() for x in r.split("|")):
                add(Severity.WARNING, f"{e.key} has no {r.split('|')[0]}", e.start, "bib-field", key=e.key, field=r.split("|")[0])
        if (y := e.get("year")) and not re.search(r"\d{4}|press|forthcoming|appear", y):
            add(Severity.WARNING, f"{e.key}: unusual year {y!r}", e.start, "bib-year", key=e.key)
        if e.get("doi") and not clean_doi(e.get("doi")):
            add(Severity.WARNING, f"{e.key}: the DOI is not valid", e.start, "bib-doi", key=e.key)
        if re.search(r"\d\s*-\s*\d", e.get("pages")) and "--" not in e.get("pages"):
            add(Severity.INFO, f"{e.key}: use -- in the page range", e.start, "bib-pages", key=e.key)
        if re.search(r"\bet al\b", e.get("author")):
            add(Severity.WARNING, f"{e.key}: list all authors, or write \"and others\"", e.start, "bib-etal", key=e.key)
        if re.search(r"(?<!\\)&", e.get("title") + e.get("journal") + e.get("booktitle")):
            add(Severity.ERROR, f"{e.key}: write \\& instead of &", e.start, "bib-amp", key=e.key)
    for a, c, why in duplicates(b.entries):
        add(Severity.WARNING, f"{c.key} looks like a duplicate of {a.key} ({why})", c.start, "duplicate-entry", key=c.key, other=a.key)
    return out


def _title(e: Entry) -> str:
    return _ascii(e.get("title")).lower()


def duplicates(entries: list[Entry]) -> list[tuple[Entry, Entry, str]]:
    out, doi, title = [], {}, {}
    for e in entries:
        if e.doi:
            d = e.doi.lower()
            if d in doi and doi[d].key != e.key:
                out.append((doi[d], e, "same DOI"))
                continue
            doi.setdefault(d, e)
        t = _title(e)
        if len(t) > 15:
            k = (t, e.year)
            o = title.get(k)
            if o and o.key != e.key and not (o.doi and e.doi and o.doi.lower() != e.doi.lower()):
                out.append((o, e, "same title and year"))
            title.setdefault(k, e)
    return out


def label(e: Entry) -> str:
    """Short description for completion lists."""
    au = to_plain(e.get("author") or e.get("editor")).split(" and ")
    first = au[0].split(",")[0].split(" ")[-1] if "," not in au[0] else au[0].split(",")[0]
    return f"{first}{' et al.' if len(au) > 2 else ' and ' + au[1].split(',')[0] if len(au) == 2 else ''} {e.year}: {' '.join(to_plain(e.get('title')).split())}"


STYLES = {
    "IEEE (numbers)": ("IEEEtran", "cite", ""), "Elsevier numbered": ("elsarticle-num", "natbib", "numbers,sort&compress"), "Elsevier author and year": ("elsarticle-harv", "natbib", "authoryear"),
    "APA (author and year)": ("apalike", "natbib", "authoryear"), "Vancouver (numbers)": ("vancouver", "natbib", "numbers"), "Author and year (plainnat)": ("plainnat", "natbib", "authoryear"),
    "ACM": ("ACM-Reference-Format", "natbib", "numbers"), "Springer LNCS": ("splncs04", "cite", ""), "Plain (numbers)": ("plain", "cite", ""), "Order of citation (unsrt)": ("unsrt", "cite", ""),
}
