"""The conversion report as HTML, Markdown and JSON."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

from .. import APP_NAME, __version__
from ..core.fsutil import write_text
from ..project.model import Project

if TYPE_CHECKING:
    from pathlib import Path

    from .engine import Conversion

CSS = """body{font:15px/1.5 'Segoe UI',system-ui,sans-serif;color:#1d2530;background:#f6f7f9;margin:0}main{max-width:960px;margin:0 auto;padding:32px 24px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px}table{border-collapse:collapse;width:100%;background:#fff}td,th{border:1px solid #dde1e7;padding:6px 10px;text-align:left;vertical-align:top}
th{background:#eef1f5;font-weight:600}.ok{color:#1c7a45;font-weight:600}.bad{color:#b3261e;font-weight:600}.sub{color:#5b6675}li{margin:4px 0}code{font-family:Consolas,monospace;font-size:13px}
.sum{display:flex;gap:12px;flex-wrap:wrap;margin:20px 0}.sum div{background:#fff;border:1px solid #dde1e7;padding:10px 16px}.sum b{display:block;font-size:18px}"""


RESULT = {"same": "same", "explained": "accounted for", "review": "review"}


def write_reports(c: Conversion, source: Project) -> Path:
    from .engine import as_json

    write_text(c.out / "conversion-report.json", as_json(c))
    write_text(c.out / "conversion-report.md", markdown(c))
    p = c.out / "conversion-report.html"
    write_text(p, to_html(c, source))
    return p


def _status(c: Conversion) -> list[tuple[str, str, bool]]:
    out = []
    if c.build:
        out.append(("Build", f"{c.build.pages} pages, {len(c.build.errors)} errors" if c.build.pages else "failed", c.build.ok))
    if c.integrity:
        n = sum(not x.ok for x in c.integrity.checks)
        out.append(("Content check", ("all text accounted for" if any(x.result == "explained" for x in c.integrity.checks) else "nothing lost") if not n else f"{n} to review", n == 0))
    out.append(("Original", "unchanged" if c.source_intact else "changed during the conversion", c.source_intact))
    out.append(("To review", str(len(c.review)), not c.review))
    return out


def markdown(c: Conversion) -> str:
    o = ["# Conversion report", "", f"{c.ms.cls} to {c.profile.cls}, {APP_NAME} {__version__}", ""]
    o += [f"- {a}: {b}" for a, b, _ in _status(c)]
    for title, items in _lists(c):
        if items:
            o += ["", f"## {title}", ""] + [f"- {x}" for x in items]
    if c.integrity:
        o += ["", "## Content check", "", "| Item | Before | After | Result |", "|---|---|---|---|"]
        o += [f"| {x.name} | {x.before} | {x.after} | {RESULT[x.result]} |" for x in c.integrity.checks]
        o += [""] + [f"- {x.name}: {x.note}" for x in c.integrity.checks if x.note]
    o += ["", "## What the template asks for", "", "| Fact | Value | Read from |", "|---|---|---|"]
    o += [f"| {f.key} | {f.value.replace('|', '/')} | {f.where or f.source} |" for f in c.profile.facts]
    return "\n".join(o) + "\n"


def _lists(c: Conversion) -> list[tuple[str, list[str]]]:
    return [
        ("To review", c.review), ("Planned changes", [f"{i.area}: {i.text}" + ("" if i.enabled else " (switched off)") for i in c.plan.items if not i.review]),
        ("Changes to commands", c.actions), ("Repairs during the build", c.repairs), ("Notes", c.notes), ("Saved separately", c.extras),
        ("Left out of the new paper (full text)", [f"{d.what}: {d.text}" for d in c.ms.dropped if d.text.strip()] + [f"Membership grade: {a.name}, {a.membership.replace("~", " ")}" for a in c.ms.authors if a.membership and c.profile.dialect != "ieee-journal"]),
    ]


def to_html(c: Conversion, source: Project) -> str:
    e = html.escape
    o = [f"<!DOCTYPE html><html lang='en'><meta charset='utf-8'><title>Conversion report</title><style>{CSS}</style><main>", "<h1>Conversion report</h1>",
         f"<div class='sub'>{e(source.main.name)}: {e(c.ms.cls)} to {e(c.profile.cls)}. {APP_NAME} {__version__}</div><div class='sum'>"]
    o += [f"<div><span class='sub'>{e(a)}</span><b class='{'ok' if g else 'bad'}'>{e(b)}</b></div>" for a, b, g in _status(c)]
    o.append("</div>")
    for title, items in _lists(c):
        if items:
            o.append(f"<h2>{title}</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in items) + "</ul>")
    if c.integrity:
        o.append("<h2>Content check</h2><p class='sub'>Both projects were parsed again, independently of the converter, and compared.</p><table><tr><th>Item<th>Before<th>After<th>Result</tr>")
        for x in c.integrity.checks:
            d = "".join(f"<div><span class='sub'>{k}:</span> {e(', '.join(v[:25]))}</div>" for k, v in (("missing", x.missing), ("added", x.added)) if v)
            o.append(f"<tr><td>{e(x.name)}<td>{x.before}<td>{x.after}<td><span class='{'ok' if x.ok else 'bad'}'>{RESULT[x.result]}</span>{d}{'<div class=sub>' + e(x.note) + '</div>' if x.note else ''}</tr>")
        o.append("</table>")
    o.append("<h2>What the template asks for</h2><table><tr><th>Fact<th>Value<th>Read from</tr>")
    o += [f"<tr><td>{e(f.key)}<td><code>{e(f.value)}</code><td>{e(f.where or f.source)}{'' if f.confidence >= 0.9 else ' <span class=sub>(likely)</span>'}</tr>" for f in c.profile.facts]
    return "".join(o) + "</table></main></html>"
