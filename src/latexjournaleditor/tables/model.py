"""Tables: LaTeX, CSV and Excel in and out, and advice when one is too wide."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..latex import specs
from ..latex.parser import Document, Env, Macro, parse, to_plain

TABULARS = ("tabular", "tabular*", "tabularx", "tabulary", "longtable")


@dataclass
class Cell:
    text: str = ""  # LaTeX
    rowspan: int = 1
    colspan: int = 1
    align: str = ""  # "" = as the column; a full column specification for merged cells
    width: str = "*"  # of \multirow
    covered: bool = False  # hidden under a merged cell


@dataclass
class Table:
    cells: list[list[Cell]]
    cols: list[str]  # one specification per column: l, c, r, p{3cm}, X ...
    rules: dict[int, str] = field(default_factory=dict)  # before row i (len(cells) = after the last)
    seps: list[str] = field(default_factory=list)  # the text between column specifications: len(cols)+1
    env: str = "tabular"
    width: str = ""  # tabular* and tabularx
    float_env: str = "table"  # table, table* or "" (bare tabular)
    placement: str = "tb"
    caption: str = ""
    label: str = ""
    caption_above: bool = True
    size: str = ""  # \small ...
    fit: str = ""  # "", "resize"
    extra: list[str] = field(default_factory=list)  # other content of the float, kept
    row_ends: dict[int, str] = field(default_factory=dict)  # [2pt] after a row

    @property
    def nrows(self) -> int:
        return len(self.cells)

    @property
    def ncols(self) -> int:
        return len(self.cols)

    @property
    def booktabs(self) -> bool:
        return any("\\toprule" in r for r in self.rules.values())

    @classmethod
    def new(cls, rows: int, cols: int, booktabs: bool = True) -> Table:
        t = cls([[Cell() for _ in range(cols)] for _ in range(rows)], ["l"] + ["c"] * (cols - 1))
        t.set_style("booktabs" if booktabs else "grid")
        return t

    # -- editing -------------------------------------------------------------
    def set_style(self, style: str) -> None:
        """booktabs, grid, horizontal or none."""
        n = self.nrows
        for r in list(self.rules):  # partial rules stay
            keep = " ".join(re.findall(r"\\(?:cmidrule|cline)(?:\([^)]*\))?\{[^}]*\}", self.rules[r])) if style in ("booktabs", "horizontal") else ""
            if keep:
                self.rules[r] = keep.replace("\\cline", "\\cmidrule") if style == "booktabs" else re.sub(r"\\cmidrule(\([^)]*\))?", r"\\cline", keep)
            else:
                del self.rules[r]
        bar = "|" if style == "grid" else ""
        self.seps = [bar] * (self.ncols + 1)
        for row in self.cells:
            for c in row:
                if c.align:
                    core = c.align.replace("|", "")
                    c.align = f"|{core}|" if bar else core
        if style == "booktabs":
            self.rules |= {0: "\\toprule", n: "\\bottomrule"}
            if n > 1:
                self.rules[1] = " ".join(x for x in ("\\midrule", self.rules.get(1, "")) if x) if 1 not in self.rules else self.rules[1]
        elif style == "grid":
            self.rules = dict.fromkeys(range(n + 1), "\\hline")
        elif style == "horizontal":
            self.rules |= {0: "\\hline", n: "\\hline"} | ({1: "\\hline"} if n > 1 else {})

    def insert_row(self, at: int) -> None:
        new = [Cell() for _ in self.cols]
        for c in range(self.ncols):  # a merged cell that crosses the new row grows
            if at < self.nrows and (o := self.owner(at, c)) and o[0] < at:
                r0, c0 = o
                new[c].covered = True
                if c == c0:
                    self.cells[r0][c0].rowspan += 1
        self.cells.insert(at, new)
        self.rules = {k + (k >= at and k > 0): v for k, v in self.rules.items()}
        self.row_ends = {k + (k >= at): v for k, v in self.row_ends.items()}

    def delete_row(self, at: int) -> None:
        if self.nrows == 1:
            return
        for c in range(self.ncols):
            if o := self.owner(at, c):
                r0, c0 = o
                cell = self.cells[r0][c0]
                if c == c0 and cell.rowspan > 1:
                    if r0 == at:  # move the merged cell down
                        self.cells[at + 1][c0] = Cell(cell.text, cell.rowspan - 1, cell.colspan, cell.align, cell.width)
                    else:
                        cell.rowspan -= 1
        del self.cells[at]
        top = {k: v for k, v in self.rules.items() if k <= at}
        for k, v in self.rules.items():
            if k > at:
                top[k - 1] = v if k - 1 not in top or k - 1 > at or "bottomrule" in v or "hline" in v and k == at + 1 else top[k - 1]
        self.rules = top
        self.row_ends = {k - (k > at): v for k, v in self.row_ends.items() if k != at}

    def insert_col(self, at: int) -> None:
        for r, row in enumerate(self.cells):
            new = Cell()
            if at < self.ncols and (o := self.owner(r, at)) and o[1] < at:
                new.covered = True
                if r == o[0]:
                    self.cells[o[0]][o[1]].colspan += 1
            row.insert(at, new)
        self.cols.insert(at, self.cols[min(at, self.ncols - 1)] if self.cols else "c")
        self.seps.insert(at + 1, self.seps[at] if at < len(self.seps) else "")
        self._shift_partial(at, 1)

    def delete_col(self, at: int) -> None:
        if self.ncols == 1:
            return
        for r, row in enumerate(self.cells):
            if o := self.owner(r, at):
                cell = self.cells[o[0]][o[1]]
                if r == o[0] and cell.colspan > 1:
                    if o[1] == at:
                        row[at + 1] = Cell(cell.text, cell.rowspan, cell.colspan - 1, cell.align, cell.width)
                    else:
                        cell.colspan -= 1
        for row in self.cells:
            del row[at]
        del self.cols[at]
        if len(self.seps) > at + 1:
            del self.seps[at + 1]
        self._shift_partial(at, -1)

    def _shift_partial(self, at: int, d: int) -> None:
        def f(m):
            a, b = int(m[3]) - 1, int(m[4]) - 1
            a, b = a + d * (a >= at and (d > 0 or a > at)), b + d * (b >= at)
            return f"\\{m[1]}{m[2] or ''}{{{a + 1}-{b + 1}}}" if b >= a else ""

        self.rules = {k: v2 for k, v in self.rules.items() if (v2 := re.sub(r"\\(cmidrule|cline)(\([^)]*\))?\{(\d+)-(\d+)\}", f, v).strip())}

    def owner(self, r: int, c: int) -> tuple[int, int] | None:
        """The merged or plain cell that occupies a position."""
        for i in range(r, -1, -1):
            for j in range(c, -1, -1):
                x = self.cells[i][j]
                if not x.covered and i + x.rowspan > r and j + x.colspan > c:
                    return i, j
        return None

    def merge(self, r0: int, c0: int, r1: int, c1: int) -> None:
        while True:  # grow until no merged cell is cut
            box = (r0, c0, r1, c1)
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    if o := self.owner(r, c):
                        x = self.cells[o[0]][o[1]]
                        r0, c0, r1, c1 = min(r0, o[0]), min(c0, o[1]), max(r1, o[0] + x.rowspan - 1), max(c1, o[1] + x.colspan - 1)
            if box == (r0, c0, r1, c1):
                break
        text = " ".join(self.cells[r][c].text for r in range(r0, r1 + 1) for c in range(c0, c1 + 1) if not self.cells[r][c].covered and self.cells[r][c].text)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                self.cells[r][c] = Cell(covered=True)
        b = self.seps[c0] if c0 < len(self.seps) else ""
        self.cells[r0][c0] = Cell(text, r1 - r0 + 1, c1 - c0 + 1, f"{b}c{b}" if c1 > c0 else "")

    def split(self, r: int, c: int) -> None:
        if o := self.owner(r, c):
            x = self.cells[o[0]][o[1]]
            for i in range(o[0], o[0] + x.rowspan):
                for j in range(o[1], o[1] + x.colspan):
                    self.cells[i][j].covered = False
            x.rowspan = x.colspan = 1
            x.align = ""

    # -- LaTeX ---------------------------------------------------------------
    def colspec(self) -> str:
        s = self.seps + [""] * (self.ncols + 1 - len(self.seps))
        return s[0] + "".join(c + s[i + 1] for i, c in enumerate(self.cols))

    def packages(self) -> list[str]:
        out = set()
        if self.booktabs or any("rule" in r for r in self.rules.values()):
            out.add("booktabs")
        if any(c.rowspan > 1 for r in self.cells for c in r):
            out.add("multirow")
        if self.env in ("tabularx", "tabulary", "longtable"):
            out.add(self.env)
        if self.fit == "resize":
            out.add("graphicx")
        if any(re.match(r"[mb]\{|>", c) for c in self.cols):
            out.add("array")
        return sorted(out)

    def body(self) -> str:
        lines = []
        for r, row in enumerate(self.cells):
            if x := self.rules.get(r):
                lines.append(x)
            parts, c = [], 0
            while c < self.ncols:
                cell = row[c]
                if cell.covered:
                    o = self.owner(r, c)
                    span = self.cells[o[0]][o[1]].colspan if o else 1
                    if o and o[1] == c and span > 1:  # lower rows of a block
                        parts.append(f"\\multicolumn{{{span}}}{{{self.cells[o[0]][o[1]].align or 'c'}}}{{}}")
                        c += span
                        continue
                    parts.append("")
                    c += 1
                    continue
                t = cell.text.strip()
                if cell.rowspan > 1:
                    t = f"\\multirow{{{cell.rowspan}}}{{{cell.width or '*'}}}{{{t}}}"
                if cell.colspan > 1 or cell.align:
                    t = f"\\multicolumn{{{cell.colspan}}}{{{cell.align or 'c'}}}{{{t}}}"
                parts.append(t)
                c += cell.colspan
            lines.append(" & ".join(parts).rstrip() + " \\\\" + self.row_ends.get(r, ""))
        if x := self.rules.get(self.nrows):
            lines.append(x)
        return "\n".join(lines)

    def tabular(self) -> str:
        w = f"{{{self.width or chr(92) + 'linewidth'}}}" if self.env in ("tabular*", "tabularx", "tabulary") else ""
        t = f"\\begin{{{self.env}}}{w}{{{self.colspec()}}}\n{self.body()}\n\\end{{{self.env}}}"
        return f"\\resizebox{{\\linewidth}}{{!}}{{%\n{t}%\n}}" if self.fit == "resize" else t

    def tex(self) -> str:
        t = self.tabular()
        if not self.float_env:
            return t
        cap = [f"\\caption{{{self.caption}}}"] if self.caption else []
        if self.label:
            cap.append(f"\\label{{{self.label}}}")
        out = [f"\\begin{{{self.float_env}}}" + (f"[{self.placement}]" if self.placement else ""), "\\centering"]
        if self.size:
            out.append(self.size)
        out += (cap if self.caption_above else []) + [t] + self.extra + ([] if self.caption_above else cap)
        return "\n".join(out + [f"\\end{{{self.float_env}}}"])


# -- reading LaTeX --------------------------------------------------------------
def split_spec(spec: str) -> tuple[list[str], list[str]]:
    """``|l|cc|`` -> columns and what stands between them."""
    cols, seps, i, cur = [], [""], 0, ""

    def grp(i: int) -> int:
        d = 0
        while i < len(spec):
            d += {"{": 1, "}": -1}.get(spec[i], 0)
            i += 1
            if d == 0:
                break
        return i

    while i < len(spec):
        ch = spec[i]
        if ch == "*" and (m := re.match(r"\*\s*\{(\d+)\}\s*", spec[i:])):
            j = i + m.end()
            k = grp(j)
            spec = spec[:i] + spec[j + 1 : k - 1] * min(int(m[1]), 200) + spec[k:]
        elif ch == ">":  # belongs to the column that follows
            k = grp(i + 1)
            cur += spec[i:k]
            i = k
        elif ch in "|:" or ch in "@!<":
            k = i + 1 if ch in "|:" else grp(i + 1)
            if ch == "<" and cols:
                cols[-1] += spec[i:k]
            else:
                seps[-1] += spec[i:k]
            i = k
        elif ch.isspace():
            i += 1
        else:
            k = i + 1
            while k < len(spec) and spec[k] in "[{":
                k = grp(k) if spec[k] == "{" else spec.find("]", k) + 1 or len(spec)
            cols.append(cur + spec[i:k])
            seps.append("")
            cur, i = "", k
    return cols, seps


_RULE = re.compile(r"\s*(\\(?:toprule|midrule|bottomrule|hline|addlinespace|specialrule|cmidrule|cline|noalign|hhline|endhead|endfirsthead|endfoot|endlastfoot)\b"
                   r"(?:\s*(?:\([^)]*\)|\[[^\]]*\]|\{[^{}]*\}))*)")


def _split_rows(doc: Document, env: Env) -> list[tuple[str, str]]:
    """(row source, what followed the ``\\\\``)"""
    skip = {id(a) for a in env.args}
    a, rows = env.body_start, []
    for n in env.children:
        if id(n) in skip:
            continue
        if isinstance(n, Macro) and n.name in ("\\", "tabularnewline"):
            m = re.match(r"\*?\s*(\[[^\]]*\])", doc.text[n.start + len(n.name) + 1 :])
            end = max(n.end, n.start + len(n.name) + 1 + (m.end() if m else 0))
            rows.append((doc.text[a : n.start], m[1] if m else ""))
            a = end
    rows.append((doc.text[a : env.body_end], ""))
    return rows


def _split_cells(row: str) -> list[str]:
    d, out, a = parse(row), [], 0
    for n in d.children:
        if n.kind == "text":
            for m in re.finditer("&", n.src):
                out.append(row[a : n.start + m.start()])
                a = n.start + m.end()
    return [*out, row[a:]]


class Unsupported(ValueError):
    """The table uses something the grid cannot show without loss."""


def from_latex(src: str) -> Table:
    doc = parse(src)
    env = next((e for e in doc.envs(*TABULARS)), None)
    if not env:
        raise Unsupported("No tabular environment was found")
    spec = env.mand[-1].inner if env.mand else ""
    cols, seps = split_spec(spec)
    if not cols:
        raise Unsupported("The column specification is empty")
    t = Table([], cols, seps=seps, env=env.name, float_env="")
    if env.name in ("tabular*", "tabularx", "tabulary"):
        t.width = env.mand[0].inner
    for r, (row, end) in enumerate(_split_rows(doc, env)):
        if re.search(r"(?<!\\)%[^\n]*\S", row):
            raise Unsupported("The table contains comments")
        rules = []
        while m := _RULE.match(row):
            rules.append(m[1])
            row = row[m.end() :]
        if rules:
            t.rules[r] = " ".join(rules)
        if not row.strip():
            if r < len(_split_rows(doc, env)) - 1:
                t.cells.append([Cell() for _ in cols])
            continue
        if end:
            t.row_ends[r] = end
        line: list[Cell] = []
        for part in _split_cells(row):
            c = _cell(part.strip())
            line.append(c)
            line += [Cell(covered=True) for _ in range(c.colspan - 1)]
        if len(line) > len(cols):
            raise Unsupported(f"Row {r + 1} has {len(line)} cells but there are {len(cols)} columns")
        t.cells.append(line + [Cell() for _ in range(len(cols) - len(line))])
    if not t.cells:
        t.cells = [[Cell() for _ in cols]]
    for r, row in enumerate(t.cells):
        for c, x in enumerate(row):
            if x.rowspan > 1 and not x.covered:
                x.rowspan = min(x.rowspan, t.nrows - r)
                for i in range(r + 1, r + x.rowspan):
                    for j in range(c, c + x.colspan):
                        if t.cells[i][j].text:
                            raise Unsupported("A merged cell covers a cell that has text")
                        t.cells[i][j] = Cell(covered=True)
    fl = next((e for e in doc.envs("table", "table*")), None)
    if fl:
        _float(t, doc, fl, env)
    elif re.sub(r"\s", "", src[: env.start] + src[env.end :]):
        raise Unsupported("There is other text around the table")
    return t


def _cell(s: str) -> Cell:
    d = parse(s)
    ns = [n for n in d.children if not (n.kind in ("text", "par") and not n.src.strip())]
    if len(ns) == 1 and isinstance(ns[0], Macro) and ns[0].name == "multicolumn" and len(ns[0].mand) == 3 and ns[0].arg(0).strip().isdigit():
        inner = _cell(ns[0].arg(2).strip())
        return Cell(inner.text, inner.rowspan, max(1, int(ns[0].arg(0))), ns[0].arg(1), inner.width)
    if len(ns) == 1 and isinstance(ns[0], Macro) and ns[0].name == "multirow" and len(ns[0].mand) == 3 and ns[0].arg(0).strip().isdigit():
        return Cell(ns[0].arg(2).strip(), max(1, int(ns[0].arg(0))), 1, "", ns[0].arg(1))
    return Cell(s)


def _float(t: Table, doc: Document, fl: Env, env: Env) -> None:
    t.float_env = fl.name
    t.placement = fl.opt[0].inner if fl.opt else ""
    skip = {id(a) for a in fl.args}
    seen = False
    for n in fl.children:
        if id(n) in skip or n.kind in ("text", "par") and not n.src.strip():
            continue
        if n is env or any(x is env for x in n.walk()):
            if n is not env:
                if isinstance(n, Macro) and n.name == "resizebox" and re.sub(r"[\s%]", "", n.mand[-1].inner[: env.start - n.mand[-1].inner_start]) == "":
                    t.fit = "resize"
                else:
                    raise Unsupported("The table is inside another command")
            seen = True
        elif isinstance(n, Macro) and n.name == "caption" and not n.opt and not n.star:
            t.caption, t.caption_above = n.arg(), not seen
        elif isinstance(n, Macro) and n.name == "label":
            t.label = n.arg()
        elif isinstance(n, Macro) and n.name == "centering":
            pass
        elif isinstance(n, Macro) and n.name in ("small", "footnotesize", "scriptsize", "tiny", "normalsize") and not seen:
            t.size = "\\" + n.name
        elif seen:
            t.extra.append(n.src.strip())
        else:
            raise Unsupported(f"{n.src[:30]!r} stands before the table")


# -- other formats ----------------------------------------------------------------
def escape(s: str) -> str:
    s = s.replace("\\", "\0")
    s = re.sub(r"([%&#$_{}])", r"\\\1", s)
    return s.replace("\0", r"\textbackslash{}").replace("~", r"\textasciitilde{}").replace("^", r"\textasciicircum{}").replace("<", "$<$").replace(">", "$>$").strip()


def from_rows(rows: list[list[str]], booktabs: bool = True, raw: bool = False) -> Table:
    rows = [r for r in rows if any(str(x).strip() for x in r)] or [[""]]
    n = max(len(r) for r in rows)
    t = Table.new(len(rows), n, booktabs)
    for i, r in enumerate(rows):
        for j, x in enumerate(r):
            t.cells[i][j].text = str(x).strip() if raw else escape(str(x))
    for j in range(n):  # numbers to the right
        col = [str(r[j]).strip() for r in rows[1:] if j < len(r) and str(r[j]).strip()]
        num = sum(bool(re.fullmatch(r"[-+−]?[\d.,]+\s*(?:%|[eE][-+]?\d+)?", x)) for x in col)
        t.cols[j] = "r" if col and num >= 0.8 * len(col) else "l"
    return t


def from_csv(path: Path) -> Table:
    from ..core.fsutil import read_text

    return from_text(read_text(path))


def from_text(s: str) -> Table:
    """CSV, semicolon or tab separated text, also from the clipboard."""
    first = s.splitlines()[0] if s.strip() else ""
    delim = "\t" if "\t" in first else ";" if first.count(";") > first.count(",") else ","
    return from_rows(list(csv.reader(io.StringIO(s), delimiter=delim)))


def sheets(path: Path) -> list[str]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        return wb.sheetnames
    finally:
        wb.close()


def from_excel(path: Path, sheet: str = "") -> Table:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else wb.active
    if ws.max_row * ws.max_column > 20000:
        raise ValueError(f"The sheet has {ws.max_row} rows and {ws.max_column} columns. That is too large for a printed table.")

    def show(c) -> str:
        v = c.value
        if v is None:
            return ""
        if isinstance(v, float):
            m = re.fullmatch(r"0(?:\.(0+))?(%?)", c.number_format or "")
            if m:
                return f"{v * (100 if m[2] else 1):.{len(m[1] or '')}f}{m[2]}"
            return f"{v:.10g}"
        return str(v)

    grid = [[show(c) for c in r] for r in ws.iter_rows()]
    while grid and not any(grid[-1]):
        grid.pop()
    n = max((max((i + 1 for i, x in enumerate(r) if x), default=0) for r in grid), default=1)
    grid = [r[:n] for r in grid]
    keep = [r for r in grid if any(r)]
    t = from_rows(grid)
    if len(keep) == len(grid):
        for m in ws.merged_cells.ranges:
            if m.max_row <= t.nrows and m.max_col <= t.ncols:
                t.merge(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1)
    wb.close()
    return t


def to_csv(t: Table) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([[" ".join(to_plain(c.text).split()) for c in r] for r in t.cells])
    return out.getvalue()


# -- width ------------------------------------------------------------------------
def estimate_width(t: Table, em: float = 10.0) -> float:
    """Rough natural width in points, before anything is compiled."""
    scale = {"\\small": 0.9, "\\footnotesize": 0.8, "\\scriptsize": 0.7, "\\tiny": 0.5}.get(t.size, 1.0) * em
    w = [0.0] * t.ncols
    for r in t.cells:
        for j, c in enumerate(r):
            if not c.covered and c.colspan == 1:
                w[j] = max(w[j], len(" ".join(to_plain(c.text, math="xxx").split())) * 0.48 * scale)
    for j, spec in enumerate(t.cols):
        if m := re.search(r"[pmb]\{([\d.]+)\s*(cm|mm|in|pt|em)\}", spec):
            w[j] = float(m[1]) * {"cm": 28.35, "mm": 2.835, "in": 72, "pt": 1, "em": em}[m[2]]
    return sum(w) + 12.0 * t.ncols


@dataclass
class Advice:
    text: str
    action: str  # wide, size, resize, tabularx, transpose
    arg: str = ""


def advise(t: Table, column_pt: float, text_pt: float, natural_pt: float = 0, cls: str = "") -> list[Advice]:
    """What to do about a table that does not fit, the gentlest option first."""
    have = text_pt if t.float_env.endswith("*") else column_pt
    w = natural_pt or estimate_width(t)
    if not have or w <= have + 1 or t.env in ("tabularx", "tabular*") or t.fit:
        return []
    over = w / have
    out = []
    if not t.size and over <= 1.12:
        out.append(Advice("Set the table in \\small", "size", "\\small"))
    elif t.size in ("", "\\small") and over <= 1.25:
        out.append(Advice("Set the table in \\footnotesize", "size", "\\footnotesize"))
    if column_pt < text_pt - 1 and not t.float_env.endswith("*") and w <= text_pt:
        out.append(Advice("Let the table span both columns", "wide"))
    if "tabularx" not in specs.CONFLICTS.get(cls, ()) and any(len(to_plain(c.text)) > 25 for r in t.cells for c in r):
        out.append(Advice("Let the text columns wrap (tabularx)", "tabularx"))
    if t.nrows < t.ncols and t.ncols > 5:
        out.append(Advice("Swap rows and columns", "transpose"))
    if over <= 1.6:
        out.append(Advice(f"Scale the table to {100 / over:.0f} %. The text becomes smaller than the journal expects.", "resize"))
    return out


def apply_advice(t: Table, a: Advice) -> None:
    if a.action == "size":
        t.size = a.arg
    elif a.action == "wide":
        t.float_env = "table*"
    elif a.action == "resize":
        t.fit = "resize"
    elif a.action == "tabularx":
        t.env, t.width = "tabularx", "\\linewidth"
        for j in range(t.ncols):
            if any(len(to_plain(r[j].text)) > 25 for r in t.cells if not r[j].covered and r[j].colspan == 1):
                t.cols[j] = "X"
        if "X" not in t.cols:
            t.cols[-1] = "X"
    elif a.action == "transpose" and all(c.rowspan == c.colspan == 1 and not c.covered for r in t.cells for c in r):
        n = Table.new(t.ncols, t.nrows, t.booktabs)
        n.cells = [[t.cells[r][c] for r in range(t.nrows)] for c in range(t.ncols)]
        t.cells, t.cols, t.rules, t.seps, t.row_ends = n.cells, n.cols, n.rules, n.seps, {}
