"""Paste of math from other programs: MathML (Word, MathType, web pages) and Unicode text."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from . import symbols as S

_OPS = {"sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min", "sup", "inf", "det", "dim", "ker", "arg", "gcd", "sinh", "cosh", "tanh", "cot", "sec", "csc",
        "arcsin", "arccos", "arctan"}
_VARIANT = {"bold": r"\mathbf", "normal": r"\mathrm", "double-struck": r"\mathbb", "script": r"\mathcal", "fraktur": r"\mathfrak", "sans-serif": r"\mathsf", "monospace": r"\mathtt",
            "bold-italic": r"\boldsymbol"}
_ACC = {"^": r"\hat", "ˆ": r"\hat", "¯": r"\bar", "‾": r"\overline", "_": r"\underline", "→": r"\vec", "⃗": r"\vec", "˙": r"\dot", "¨": r"\ddot", "~": r"\tilde", "˜": r"\tilde",
        "ˇ": r"\check", "⏞": r"\overbrace", "⏟": r"\underbrace", "̂": r"\hat", "̃": r"\tilde", "̅": r"\bar", "̇": r"\dot"}


_SUP = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", "0123456789+-=()ni", strict=True))
_SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎", "0123456789+-=()", strict=True))


def find_mathml(s: str) -> str | None:
    m = re.search(r"<(?:\w+:)?math\b.*?</(?:\w+:)?math>", s, re.S)
    return m[0] if m else None


def chars(s: str) -> str:
    """Unicode math characters as LaTeX commands."""
    out = ""
    for ch in s:
        t = S.FROM_CHAR.get(ch)
        if t is None:
            t = {"%": r"\%", "&": r"\&", "#": r"\#", "$": r"\$", "{": r"\{", "}": r"\}", "_": r"\_"}.get(ch, ch)
        if out and t[:1].isalpha() and re.search(r"\\[A-Za-z]+$", out):
            out += " "
        out += t
    return out


def _join(parts: list[str]) -> str:
    out = ""
    for p in parts:
        if out and p[:1].isalpha() and re.search(r"\\[A-Za-z]+$", out):
            out += " "
        out += p
    return out


def _g(s: str) -> str:
    return "{" + s + "}"


def mathml_to_latex(src: str) -> str:
    src = re.sub(r"<!DOCTYPE[^>]*>|<!ENTITY[^>]*>", "", src)
    src = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#)(\w+);", lambda m: html.escape(html.unescape(m[0])), src)
    src = re.sub(r"(</?)\w+:", r"\1", src)
    src = re.sub(r'\s(?:xmlns(?::\w+)?|\w+:\w+)="[^"]*"', "", src)
    try:
        root = ET.fromstring(src)
    except ET.ParseError as e:
        raise ValueError(f"The MathML could not be read: {e}") from None
    return _conv(root).strip()


def _kids(e) -> list[str]:
    ks, out, i = list(e), [], 0
    while i < len(ks):
        # Fences written as plain operators around a table or fraction grow with their content
        out.append(_conv(ks[i]))
        i += 1
    return out


def _conv(e) -> str:
    t, txt = e.tag, (e.text or "").strip()
    if t in ("math", "mrow", "mstyle", "mpadded", "mphantom", "merror"):
        ks = list(e)
        if t == "mrow" and len(ks) >= 3 and ks[0].tag == ks[-1].tag == "mo" and (ks[0].text or "").strip() in "([{|‖⟨" and any(x.tag in ("mtable", "mfrac") or x.find(".//mtable") is not None for x in ks[1:-1]):
            o, c = (chars((x.text or "").strip()) or "." for x in (ks[0], ks[-1]))
            return f"\\left{o} {_join([_conv(x) for x in ks[1:-1]])} \\right{c}"
        return _join(_kids(e))
    if t == "semantics":
        for a in e.findall("annotation"):
            if "tex" in (a.get("encoding") or "").lower() and (a.text or "").strip():
                return a.text.strip()
        return _conv(e[0]) if len(e) else ""
    if t in ("annotation", "annotation-xml", "maligngroup", "malignmark"):
        return ""
    if t == "mi":
        if txt in _OPS:
            return "\\" + txt
        s = chars(txt)
        v = e.get("mathvariant")
        if len(txt) > 1 and txt.isalpha() and txt.isascii():
            return (_VARIANT.get(v or "", r"\mathrm")) + _g(s)
        return _VARIANT[v] + _g(s) if v in _VARIANT and not (v == "normal" and s.startswith("\\")) else s
    if t == "mn":
        return chars(txt)
    if t == "mo":
        return "\\" + txt if txt in _OPS else chars(txt)
    if t in ("mtext", "ms"):
        s = e.text or ""
        return r"\text" + _g(re.sub(r"([%&#$_{}])", r"\\\1", s)) if s.strip() else r"\ " if s else ""
    if t == "mspace":
        return r"\\" if e.get("linebreak") == "newline" else r"\,"
    k = [_conv(x) for x in e]
    if t == "mfrac" and len(k) == 2:
        return (r"\binom" if e.get("linethickness") in ("0", "0pt") else r"\frac") + _g(k[0]) + _g(k[1])
    if t == "msqrt":
        return r"\sqrt" + _g(_join(k))
    if t == "mroot" and len(k) == 2:
        return f"\\sqrt[{k[1]}]" + _g(k[0])
    if t in ("msub", "munder", "msup", "mover") and len(k) == 2:
        if t in ("munder", "mover") and (raw := (e[1].text or "").strip()) in _ACC and e[1].tag == "mo":
            return _ACC[raw] + _g(k[0])
        base = k[0] if len(k[0]) == 1 or re.fullmatch(r"\\[A-Za-z]+(\{[^{}]*\})?", k[0]) else _g(k[0])
        return base + ("_" if t in ("msub", "munder") else "^") + _g(k[1])
    if t in ("msubsup", "munderover") and len(k) == 3:
        base = k[0] if len(k[0]) == 1 or re.fullmatch(r"\\[A-Za-z]+(\{[^{}]*\})?", k[0]) else _g(k[0])
        return base + "_" + _g(k[1]) + "^" + _g(k[2])
    if t == "mfenced":
        o, c = e.get("open", "("), e.get("close", ")")
        seps = e.get("separators", ",").replace(" ", "") or ""
        body = k[0] if k else ""
        for i, x in enumerate(k[1:]):
            body += (seps[min(i, len(seps) - 1)] if seps else "") + x
        return f"\\left{chars(o) or '.'} {body} \\right{chars(c) or '.'}"
    if t == "mtable":
        return "\\begin{matrix}\n" + " \\\\\n".join(" & ".join(_conv(d) for d in r) for r in e if r.tag in ("mtr", "mlabeledtr")) + "\n\\end{matrix}"
    if t in ("mtd", "mtr"):
        return _join(k)
    if t == "menclose":
        return r"\boxed" + _g(_join(k))
    return _join(k) or chars(txt)


def paste(text: str, html_text: str = "") -> str:
    """LaTeX for whatever math is on the clipboard."""
    for s in (html_text, text):
        if m := find_mathml(s or ""):
            return mathml_to_latex(m)
    t = text.strip()
    for a, b in (("$$", "$$"), ("$", "$"), ("\\[", "\\]"), ("\\(", "\\)")):
        if t.startswith(a) and t.endswith(b) and len(t) > len(a) + len(b):
            return t[len(a) : -len(b)].strip()
    if t.isascii():
        return t
    for run, mark in ((_SUP, "^"), (_SUB, "_")):
        t = re.sub(f"[{''.join(run)}]+", lambda m, run=run, mark=mark: f"{mark}{{{''.join(run[c] for c in m[0])}}}", t)
    return re.sub(r"(\\[A-Za-z]+)\s+(?=[^A-Za-z])", r"\1 ", _join([chars(c) if not c.isascii() else c for c in t]))
