"""Turns TeX, BibTeX and Biber logs into diagnostics."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..core.diagnostics import Diagnostic, Severity

E, W, I = Severity.ERROR, Severity.WARNING, Severity.INFO

HINTS: list[tuple[str, str]] = [
    (r"Undefined control sequence", "The command is misspelled, or the package that defines it is not loaded."),
    (r"Missing \$ inserted", "A math symbol such as _ or ^ is used in normal text. Put it in $...$ or write \\_."),
    (r"File `.*' not found", "Install the package that contains this file, or add the file to the project."),
    (r"Option clash for package (\S+)", "The package is loaded twice with different options. Keep one \\usepackage line, or use \\PassOptionsToPackage before \\documentclass."),
    (r"Command .* already defined", "Two packages, or a package and your preamble, define the same command. Rename yours or use \\renewcommand."),
    (r"Environment .* undefined", "The environment is misspelled, or its package is not loaded."),
    (r"Misplaced alignment tab", "An & outside a table or alignment. In text, write \\&."),
    (r"Extra alignment tab", "This row has more & than the table has columns."),
    (r"Runaway argument|Paragraph ended before", "A closing brace } is missing before this point."),
    (r"Missing \} inserted|Extra \}|Too many \}'s", "Braces do not match. Look for a missing { or } near this line."),
    (r"\\begin\{(.*)\} .*ended by \\end\{(.*)\}", "Two environments overlap. Close the inner one first."),
    (r"Double (sub|super)script", "Two _ or two ^ in a row. Group them: x_{a_b}."),
    (r"Dimension too large", "A length exceeds what TeX can handle, often from an image with a broken size."),
    (r"Unicode character", "This character has no definition with pdfLaTeX. Use its LaTeX command, or build with LuaLaTeX or XeLaTeX."),
    (r"Not in outer par mode", "A float or \\marginpar is used where it is not allowed, for example inside a minipage."),
    (r"Too many unprocessed floats", "Too many figures are waiting. Add \\clearpage or allow more placement options."),
    (r"Illegal parameter number|You can't use `macro parameter", "A # appears outside a macro definition. In text, write \\#."),
    (r"Emergency stop|Fatal error", "TeX stopped early. Fix the first error in the list."),
    (r"Unknown graphics extension|Cannot determine size", "The image format is not supported by this engine."),
    (r"fontspec.*error|requires either XeTeX or LuaTeX", "This document needs XeLaTeX or LuaLaTeX. Change the engine in the Build tab."),
]


def hint_for(msg: str) -> str:
    return next((h for p, h in HINTS if re.search(p, msg)), "")


@dataclass
class LogReport:
    diagnostics: list[Diagnostic] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    rerun: bool = False
    pages: int = 0
    undefined_citations: list[str] = field(default_factory=list)
    undefined_refs: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == E]


_FLE = re.compile(r"^((?:[A-Za-z]:)?[^:\n]*?\.\w{1,5}):(\d+): (.*)$")
_LNUM = re.compile(r"^l\.(\d+) (.*)$")
_BOX = re.compile(r"^(Over|Under)full \\([hv])box \((.*?)\)(?: in (?:paragraph|alignment) at lines (\d+)--(\d+)| detected at line (\d+)| has occurred.*)?")
_WARN = re.compile(r"^(?:(LaTeX(?: Font)?)|(Package|Class) (\S+)) Warning: (.*)$")
_MISSING = re.compile(r"(?:File `([^']+)' not found|I can't find file `([^']+)'|! Package \S+ Error: File `([^']+)' not found)")
_FONT_MISSING = re.compile(r"Font \S+=(\S+?)(?: at \S+)? not loadable: Metric \(TFM\) file(?: or installed font)? not found")
_OPEN = re.compile(r"\((\"?)((?:[A-Za-z]:)?[^()\"\n]*?\.(?:tex|ltx|cls|sty|cfg|clo|def|aux|bbl|toc|out|fd|tikz|code\.tex|dfu|ldf|lof|lot|ind|gls|mkii))\1(?=[\s()]|$)")


def parse_log(text: str, root: Path | None = None) -> LogReport:
    r = LogReport()
    lines = text.splitlines()
    stack: list[str] = []
    seen: set[tuple] = set()

    def add(sev: Severity, msg: str, file: str, line: int, code: str, **data) -> None:
        key = (sev, msg, file, line)
        if key in seen:
            return
        seen.add(key)
        r.diagnostics.append(Diagnostic(sev, msg, _norm(file, root), line, code, "build", hint_for(msg), data))

    i = 0
    while i < len(lines):
        s = lines[i]
        i += 1
        if m := _MISSING.search(s):
            name = next(g for g in m.groups() if g)
            if name not in r.missing_files:
                r.missing_files.append(name)
        if m := _FONT_MISSING.search(s):
            r.missing_files.append(m[1] + ".tfm")
        m = _FLE.match(s)
        if m and not s.startswith("(") or s.startswith("! "):
            if m:
                file, line, msg = m[1], int(m[2]), m[3]
            else:
                file, line, msg = (stack[-1] if stack else ""), 0, s[2:]
            ctx = ""
            for k in range(i, min(i + 14, len(lines))):
                if _FLE.match(lines[k]) or lines[k].startswith("! "):
                    break
                if n := _LNUM.match(lines[k]):
                    line = line or int(n[1])
                    ctx = n[2]
                    break
                if msg and lines[k].startswith("(") and lines[k][1:2] in " \t":
                    pass
            if msg.startswith("Undefined control sequence") and (c := re.search(r"(\\[A-Za-z@]+|\\.)\s*$", ctx)):
                msg = f"Undefined control sequence: {c[1]}"
            # LaTeX continues long messages on lines starting with "(package)"
            while i < len(lines) and re.match(r"^\(\w[\w-]*\)\s{4,}", lines[i]):
                msg += " " + lines[i].split(")", 1)[1].strip()
                i += 1
            if "Fatal error occurred" in msg or msg.startswith("==>"):
                continue
            add(E, msg.strip(), file, line, "tex-error", context=ctx)
            continue
        if m := _WARN.match(s):
            msg = m[4]
            while i < len(lines) and lines[i].strip() and not msg.rstrip().endswith(".") and (
                re.match(r"^\(\S+\)\s+", lines[i]) or (m[1] and lines[i].startswith(" "))
            ):
                msg += " " + re.sub(r"^\(\S+\)\s+", "", lines[i]).strip()
                i += 1
            ln = re.search(r"on input line (\d+)", msg)
            line = int(ln[1]) if ln else 0
            low = msg.lower()
            if "rerun" in low:
                r.rerun = True
                continue
            who = m[3] or ""
            if c := re.search(r"Citation [`'\"]([^'`\"]+)['\"]", msg):
                r.undefined_citations.append(c[1])
                add(W, f"Undefined citation: {c[1]}", stack[-1] if stack else "", line, "undefined-citation", key=c[1])
            elif c := re.search(r"Reference `([^']+)'", msg):
                r.undefined_refs.append(c[1])
                add(W, f"Undefined reference: {c[1]}", stack[-1] if stack else "", line, "undefined-ref", key=c[1])
            elif who == "epstopdf" and "Shell escape" in msg:
                continue  # off on purpose; EPS files are converted before the build
            elif "There were undefined" in msg or "multiply-defined labels" in msg:
                continue
            elif m[1] == "LaTeX Font":
                add(I, msg, stack[-1] if stack else "", line, "font")
            else:
                add(W, (f"{who}: " if who else "") + msg, stack[-1] if stack else "", line, "tex-warning")
            continue
        if m := _BOX.match(s):
            amount = m[3]
            line = int(m[4] or m[6] or 0)
            pt = re.search(r"([\d.]+)pt too", amount)
            big = m[1] == "Over" and pt and float(pt[1]) > 5
            add(W if big else I, f"{m[1]}full \\{m[2]}box ({amount})", stack[-1] if stack else "", line,
                "overfull" if m[1] == "Over" else "underfull", points=float(pt[1]) if pt else 0.0)
            continue
        if m := re.search(r"Output written on .*? \((\d+) pages?", s):
            r.pages = int(m[1])
            continue
        if "Rerun to get" in s or "Rerun LaTeX" in s:
            r.rerun = True
        # File stack, used to attribute warnings
        pos = 0
        while pos < len(s):
            if s[pos] == "(":
                if m := _OPEN.match(s, pos):
                    stack.append(m[2])
                    pos = m.end()
                    continue
                stack.append(stack[-1] if stack else "")
            elif s[pos] == ")" and stack:
                stack.pop()
            pos += 1
    return r


def _norm(file: str, root: Path | None) -> str:
    if not file:
        return ""
    p = Path(file.strip().strip('"'))
    if root and not p.is_absolute():
        p = root / p
    return str(p.resolve()) if p.is_absolute() else str(p)


def parse_bibtex(text: str, root: Path | None = None) -> list[Diagnostic]:
    out = []
    lines = text.splitlines()
    for k, s in enumerate(lines):
        if m := re.match(r"Warning--(.*)", s):
            msg = m[1]
            loc = re.match(r"--line (\d+) of file (.*)", lines[k + 1]) if k + 1 < len(lines) else None
            if c := re.search(r"I didn't find a database entry for \"(.+?)\"", msg):
                out.append(Diagnostic(E, f"No bibliography entry for {c[1]}", code="missing-entry", source="build", data={"key": c[1]}))
            else:
                out.append(Diagnostic(W, msg, _norm(loc[2], root) if loc else "", int(loc[1]) if loc else 0, "bibtex", "build"))
        elif m := re.match(r"(.*)---line (\d+) of file (.*)", s):
            out.append(Diagnostic(E, m[1], _norm(m[3], root), int(m[2]), "bibtex", "build"))
        elif m := re.match(r"I couldn't open (.*)", s):
            out.append(Diagnostic(E, s, code="bibtex-file", source="build", data={"file": m[1].split()[-1]}))
        elif m := re.match(r"(?:\[\d+\] \S+?> )?(WARN|ERROR) - (.*)", s):  # biber
            if c := re.search(r"I didn't find a database entry for '(.+?)'", m[2]):
                out.append(Diagnostic(E, f"No bibliography entry for {c[1]}", code="missing-entry", source="build", data={"key": c[1]}))
            else:
                out.append(Diagnostic(E if m[1] == "ERROR" else W, m[2], code="biber", source="build"))
    return out
