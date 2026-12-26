"""Editing commands of the main window: formatting, insertions, layout. Each one goes through latex.format."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QInputDialog, QLineEdit, QPlainTextEdit

from ..biblio import refs
from ..biblio.bibtex import parse_bib
from ..core.fsutil import read_text_format, write_text
from ..latex import format as F
from ..latex import mathml, specs
from ..latex.edits import Edit, apply
from ..latex.mathtree import DISPLAY
from ..latex.parser import Document, Env, Macro
from ..project.model import IMAGE_EXTS
from ..tables import model as T
from .dialogs import EquationDialog, FigureDialog, Form, Picker, TableDialog, combo

TABULAR = ("tabular", "tabular*", "tabularx", "tabulary", "longtable")


class Actions:
    """Mixed into the main window."""

    # -- plumbing --
    def doc(self) -> Document | None:
        t = self.tab()
        return self.parsed(t.path) if t else None

    def parsed(self, p: Path) -> Document:
        if self.project:
            return self.project.parsed(p)[0]
        from ..latex.parser import parse

        return parse(self.tab().text())

    def cls(self) -> str:
        p = self.project
        return F.doc_class(p.parsed(p.main)[0]) if p and p.main else F.doc_class(self.doc()) if self.tab() else ""

    def all_labels(self) -> set[str]:
        p = self.project
        return {k for f in p.tex_files() for k in p.parsed(f)[1].labels} if p and p.main else set()

    def do(self, fn, *a, at: tuple[int, int] | None = None, **kw) -> bool:
        """Run a formatting function on the selection and apply its result."""
        t = self.tab()
        if not t or not t.is_tex:
            self.say("Open a .tex file first.")
            return False
        F.WANTED.clear()
        s = at or F.snap(self.doc(), *t.selection())
        c = fn(self.doc(), *s, *a, **kw) if fn not in (F.new_item, F.cross_ref, F.cite, F.shift_heading) else fn(self.doc(), s[1], *a, **kw)
        return self.change(c)

    def change(self, c: F.Change) -> bool:
        if c.refused:
            self.say(c.refused, "warning")
            return False
        self.tab().change(c)
        self.want_packages()
        if c.warnings:
            self.say(" ".join(c.warnings), "warning")
        return True

    def want_packages(self) -> None:
        """Packages an included file needs go to the main file."""
        p = self.project
        want, F.WANTED[:] = list(dict.fromkeys(F.WANTED)), []
        if not want or not p or not p.main or self.tab().path == p.main:
            return
        added = []
        for n, o in want:
            es = F.ensure_package(p.parsed(p.main)[0], n, o)
            if es:
                self.edit_file(p.main, es)
                added.append(n)
        if added:
            self.say(f"Added {', '.join(added)} to {p.rel(p.main)}.")

    def main_do(self, fn, *a, **kw) -> bool:
        """Layout commands change the main file. The journal's own settings are guarded."""
        from .dialogs import ask

        p = self.project
        main = p.main if p and p.main else self.tab().path if self.tab() else None
        if not main:
            self.say("Open a manuscript first.")
            return False
        c = fn(self.parsed(main), *a, **kw)
        if c.refused:
            self.say(c.refused, "warning")
            return False
        if not c.edits:
            self.say("Nothing to change.")
            return False
        if c.warnings and not ask(self, "Journal format", c.warnings[0], "Change it anyway"):
            return False
        self.edit_file(main, c.edits)
        self.say(f"Changed {main.name}.")
        return True

    def edit_file(self, f: Path, edits: list[Edit]) -> None:
        """Edits to any project file: in its buffer when it is open, else on disk."""
        f = Path(f)
        if not edits:
            return
        if b := self.buffers.get(f):
            t = self.tab_of(f)
            if t is self.tab():
                a, b_ = t.selection()
                from ..latex.edits import map_pos

                t.apply(edits, (map_pos(a, edits), map_pos(b_, edits)))
            else:
                from .editor import apply_edits

                apply_edits(b.doc, edits)
        else:
            s, fmt = read_text_format(f)
            write_text(f, apply(s, edits), fmt)
        self.later()

    # -- text --
    def fmt(self, name: str) -> None:
        self.do(F.style, name)

    def sub_super(self, cmd: str) -> None:
        t = self.tab()
        if t and F.where(self.doc(), t.selection()[0]).math:
            a, b = t.selection()
            s = t.text()[a:b]
            self.change(F.insert(self.doc(), a, b, f"{'_' if cmd == 'textsubscript' else '^'}{{{s}}}", 2 + len(s)))
        else:
            self.do(F.inline, cmd)

    def clear_format(self) -> None:
        t = self.tab()
        if not t:
            return
        a, b = t.selection()
        d, es = self.doc(), []
        names = {*F.INLINE.values(), "textcolor", "hl", "sout", "textsuperscript", "textsubscript"}
        for m in d.macros(*names):
            if m.mand and (a <= m.start and m.end <= b if a != b else m.start <= a <= m.end):
                g = m.mand[-1]
                es += [Edit(m.start, g.inner_start, ""), Edit(g.inner_end, m.end, "")]
        if es:
            self.edit_file(t.path, es)

    def label_here(self) -> None:
        t = self.tab()
        if not t:
            return
        have = self.all_labels()
        w = F.where(self.doc(), t.selection()[1])
        pre = next((k for e, k in (("figure", "fig"), ("table", "tab"), ("equation", "eq"), ("align", "eq"), ("algorithm", "alg")) if any(x.startswith(e) for x in w.envs)), "sec" if w.section else "")
        s, ok = QInputDialog.getText(self, "Label", "Name:", text=F.next_label(have, pre or "sec"))
        s = re.sub(r"[{}\\%#~\s,]", "", s)
        if ok and s:
            if s in have:
                return self.say(f"The label {s} already exists.", "warning")
            self.do(F.insert, f"\\label{{{s}}}", at=(t.selection()[1],) * 2)
        return None

    def link(self) -> None:
        t = self.tab()
        if not t:
            return
        a, b = t.selection()
        d = Form(self, "Hyperlink", {"url": ("Address", QLineEdit()), "text": ("Text", QLineEdit(t.text()[a:b]))}, ok="Insert")
        if d.exec() and d.get("url").strip():
            u = re.sub(r"(?<!\\)([%#])", r"\\\1", d.get("url").strip())
            s = d.get("text").strip()
            self.do(F.insert, f"\\href{{{u}}}{{{s}}}" if s else f"\\url{{{u}}}", needs=("hyperref",))

    def xref(self) -> None:
        p = self.project
        if not p or not self.tab():
            return
        rows = []
        nums = self.numbers()[0]
        for f in p.tex_files():
            doc, fx = p.parsed(f)
            titles: dict[str, str] = {}

            def go(items) -> None:
                for x in items:
                    if x.label:
                        titles[x.label] = f"{x.kind.rstrip('*').capitalize()}: {x.title}"
                    go(x.children)

            go(fx.outline)
            for k, ps in fx.labels.items():
                rows.append((k, k + (f"  ({nums[k]})" if k in nums else ""), titles.get(k) or " ".join(doc.text[ps[0] : ps[0] + 90].split())))
        if not rows:
            return self.say("The project has no labels yet.")
        d = Picker(self, "Cross-reference", rows, options=[("Automatic", "auto"), ("Number (\\ref)", "ref"), ("Equation number (\\eqref)", "eqref"), ("Page (\\pageref)", "pageref"), ("Name and number (\\autoref)", "autoref"), ("Name and number (\\cref)", "cref")])
        if d.exec() and d.values():
            self.do(F.cross_ref, d.values()[0], d.opt.currentData())
        return None

    def cite(self) -> None:
        p = self.project
        if not p or not self.tab():
            return
        rows, seen = [], set()
        for b in p.bib_files():
            for e in parse_bib(p.text(b)).entries:
                if e.key not in seen:
                    seen.add(e.key)
                    rows.append((e.key, refs.label(e), e.key))
        for f in p.tex_files():
            for k in p.parsed(f)[1].bibitems:
                if k not in seen:
                    seen.add(k)
                    rows.append((k, k, "from the reference list in the document"))
        if not rows:
            return self.say("The project has no references yet. Add some in the bibliography manager.", "info", [("Open it", self.bibliography)])
        d = Picker(self, "Citation", rows, True, [("Automatic", "auto"), ("\\cite", "cite"), ("In the text (\\citet)", "citet"), ("In brackets (\\citep)", "citep"), ("\\textcite", "textcite"), ("\\parencite", "parencite"), ("Only list it (\\nocite)", "nocite")])
        if d.exec() and d.values():
            self.do(F.cite, d.values(), d.opt.currentData())
        return None

    def insert_cite(self, keys: list[str]) -> None:
        if self.do(F.cite, keys):
            self.say(f"Cited {', '.join(keys)}.")

    def rename_key(self, old: str, new: str) -> None:
        p = self.project
        for f in p.tex_files():
            doc, _ = p.parsed(f)
            es = []
            for m in doc.macros(*specs.CITE):
                for g in m.mand[-1:]:
                    s = re.sub(rf"(?<![^,\s]){re.escape(old)}(?=\s*(?:,|$))", lambda _: new, g.inner)
                    if s != g.inner:
                        es.append(Edit(g.inner_start, g.inner_end, s))
            self.edit_file(f, es)

    def insert_text(self, s: str) -> None:
        t = self.tab()
        if t:
            a, b = t.selection()
            self.change(F.insert(self.doc(), b, b, s, block="\\begin{" in s) if t.is_tex else F.Change([Edit(b, b, s)], (b + len(s),) * 2))

    def insert_input(self, f: Path) -> None:
        p = self.project
        t = self.tab()
        if not t or not t.is_tex:
            return self.say("Open the file that should input it first.")
        if f == t.path:
            return self.say("A file cannot input itself.")
        base = (p.main or t.path).parent
        n = Path(__import__("os").path.relpath(f, base)).as_posix()
        return self.do(F.insert, f"\\input{{{n[:-4] if n.endswith('.tex') else n}}}", block=True)

    def symbol(self, s: str) -> None:
        """A symbol from the ribbon: in formulas as it is, in text inside $...$."""
        t = self.tab()
        if not t:
            return
        a, b = t.selection()
        w = F.where(self.doc(), a)
        cur = s.find("{}") + 1 if "{}" in s else len(s)
        if s[:1] in "^_":
            s, cur = s + "{}", 2
        if w.math:
            nxt = t.text()[b : b + 1]
            s += " " if re.search(r"\\[A-Za-z]+$", s) and nxt.isalpha() else ""
            self.do(F.insert, s, cur if cur <= len(s) else None)
        else:
            self.do(F.insert, f"${s}$", cur + 1)

    # -- objects --
    def enclosing(self, pos: int, end: int | None = None):
        """(kind, node) of the formula, table or figure around a position."""
        d = self.doc()
        end = pos if end is None else end
        n = d.node_at(pos)
        if n is None or n.start == pos and pos and end == pos and (q := d.node_at(pos - 1)) is not None and q.end > pos:
            n = d.node_at(pos - 1) if pos else n
        chain = [n, *n.ancestors()] if n is not None else []
        for x in chain:
            if not x.start <= pos <= end <= x.end:
                continue
            if x.kind == "math":
                return "math", x
            if isinstance(x, Env):
                b = x.name.rstrip("*")
                if x.name in DISPLAY or b in ("equation", "align", "gather", "multline"):
                    return "math", x
                if b in ("table", "wraptable") or x.name in TABULAR and not any(isinstance(y, Env) and y.name.rstrip("*") == "table" for y in x.ancestors()):
                    return "table", x
                if b == "figure":
                    return "figure", x
        return "", None

    def edit_here(self) -> None:
        t = self.tab()
        if not t or not t.is_tex:
            return
        k, n = self.enclosing(*t.selection())
        if n is None:
            return self.say("Put the cursor in a formula, table or figure first.")
        self.edit_object(k, n.start, n.end)
        return None

    def edit_object(self, kind: str, a: int, b: int) -> None:
        t = self.tab()
        src = t.text()[a:b]
        if kind == "math":
            self.equation_dialog(at=(a, b), src=src)
        elif kind == "table":
            self.table_dialog(at=(a, b), src=src)
        elif kind == "figure":
            self.figure_edit(a, b)
        elif kind == "cite":
            from .managers import Bibliography  # noqa: F401

            self.bibliography(re.split(r"[{},]", src)[1:2])
        elif kind == "ref":
            m = re.search(r"\{([^{},]+)", src)
            if m:
                self.goto_label(m[1])
        else:
            self.source_dialog(a, b)

    def source_dialog(self, a: int, b: int) -> None:
        """The source of a construct the visual view shows as a block."""
        from . import theme
        from .editor import Highlighter

        t = self.tab()
        e = QPlainTextEdit(t.text()[a:b])
        e.setFont(theme.mono(10.5))
        e.setMinimumSize(640, 300)
        e.hl = Highlighter(e.document())
        d = Form(self, "LaTeX source", {"s": ("", e)}, "This part has no visual form. Edit its source here.")
        if d.exec():
            s = d.get("s")
            if not F._balanced(s):
                return self.say("The braces or environments do not match. The source was not changed.", "warning")
            t.apply([Edit(a, b, s)], (a + len(s),) * 2)
        return None

    def macros(self) -> dict:
        from .mathview import macros_of

        p = self.project
        return macros_of(p.parsed(p.main)[0] if p and p.main else self.doc())

    def equation(self, env: str = "equation") -> None:
        t = self.tab()
        if not t or not t.is_tex:
            return self.say("Open a .tex file first.")
        a, b = t.selection()
        k, n = self.enclosing(a, b)
        if k == "math":
            return self.equation_dialog(at=(n.start, n.end), src=t.text()[n.start : n.end])
        sel = t.text()[a:b]
        src = ""
        if sel.strip() and F._balanced(sel):
            src = f"${sel.strip()}$" if env == "$" else f"\\begin{{{env}}}\n{sel.strip()}\n\\end{{{env}}}"
        elif env not in ("$", "equation"):
            src = f"\\begin{{{env}}}\n  &= \n\\end{{{env}}}" if env == "align" else f"\\begin{{{env}}}\n  \n\\end{{{env}}}"
        return self.equation_dialog(at=(a, b), src=src, inline=env == "$", new=True)

    def equation_dialog(self, at: tuple[int, int], src: str = "", inline: bool = False, new: bool = False) -> None:
        t = self.tab()
        labs = self.all_labels() - set(re.findall(r"\\label\{([^{}]*)\}", src))
        d = EquationDialog(self, src, self.macros(), labs, inline)
        if not d.exec():
            return
        s = d.result_tex()
        if new:
            block = not s.startswith("$")
            self.change(F.insert(self.doc(), *at, s, needs=tuple(d.packages()), block=block))
        else:
            if s == src:
                return
            es = [e for p in d.packages() for e in F.ensure_package(self.doc(), p)]
            from ..latex.edits import map_pos

            t.apply([*es, Edit(*at, s)], (map_pos(at[0], es) + len(s),) * 2)
            self.want_packages()

    def paste_math(self) -> None:
        m = QApplication.clipboard().mimeData()
        if m is None:
            return self.say("The clipboard is in use by another program. Try again.", "warning")
        ht = m.html() if m.hasHtml() else ""
        for f in m.formats():
            if "mathml" in f.lower():
                ht = bytes(m.data(f)).decode("utf-8", "replace")
        s = mathml.paste(m.text(), ht)
        if not s or not s.strip():
            return self.say("The clipboard has no formula in MathML or LaTeX.")
        t = self.tab()
        if not t:
            return None
        w = F.where(self.doc(), t.selection()[0])
        s = s.strip()
        if not w.math and not s.startswith(("$", "\\[", "\\(", "\\begin")):
            return self.equation_dialog(at=t.selection(), src=f"${s}$", new=True)
        return self.insert_text(s)

    def table_dialog(self, at: tuple[int, int] | None = None, src: str = "", table: T.Table | None = None) -> None:
        t = self.tab()
        if not t or not t.is_tex:
            return self.say("Open a .tex file first.")
        if at is None and table is None:
            k, n = self.enclosing(*t.selection())
            if k == "table":
                at, src = (n.start, n.end), t.text()[n.start : n.end]
        if src:
            try:
                table = T.from_latex(src)
            except (ValueError, IndexError) as e:
                self.say(f"The table editor cannot show this table: {e}. Its source opens instead.", "warning")
                return self.source_dialog(*at)
        labs = self.all_labels() - ({table.label} if table else set())
        d = TableDialog(self, table, cls=self.cls(), labels=labs)
        if not src and table:
            d.setWindowTitle("New table")
        if not d.exec():
            return None
        s = d.result_tex()
        if src:
            if table.tex() == s:
                return None
            es = [e for p in d.t.packages() for e in F.ensure_package(self.doc(), p)]
            from ..latex.edits import map_pos

            t.apply([*es, Edit(*at, s)], (map_pos(at[0], es) + len(s),) * 2)
            self.want_packages()
        else:
            b = t.selection()[1]
            self.change(F.insert(self.doc(), b, b, s, needs=tuple(d.t.packages()), block=True))
        return None

    def quick_table(self, r: int, c: int) -> None:
        self.table_dialog(table=T.Table.new(r, c))

    def import_table(self, f: Path | None = None) -> None:
        from PySide6.QtWidgets import QFileDialog

        if not f:
            s, _ = QFileDialog.getOpenFileName(self, "Import a table", "", "Tables (*.xlsx *.xlsm *.csv *.tsv *.txt)")
            if not s:
                return
            f = Path(s)
        try:
            if f.suffix.lower().startswith(".xls"):
                ns = T.sheets(f)
                n = ns[0]
                if len(ns) > 1:
                    n, ok = QInputDialog.getItem(self, "Excel", "Sheet:", ns, 0, False)
                    if not ok:
                        return
                t = T.from_excel(f, n)
            else:
                t = T.from_csv(f)
        except Exception as e:
            return self.say(f"{f.name} could not be read: {e}", "error")
        return self.table_dialog(table=t)

    def figure_dialog(self, files: list[Path] | None = None) -> None:
        t = self.tab()
        if not t or not t.is_tex or not self.need_project():
            return
        p = self.project
        main = p.parsed(p.main)[0] if p.main else self.doc()
        d = FigureDialog(self, p, self.cls(), files, self.all_labels(), set(F.packages(main)))
        if not d.exec():
            return
        try:
            s, pk = d.result_tex()
        except Exception as e:
            return self.say(f"The image could not be added: {e}", "error")
        b = t.selection()[1]
        self.change(F.insert(self.doc(), b, b, s, needs=pk, block=True))
        self.explorer.refresh()
        return None

    def figure_edit(self, a: int, b: int) -> None:
        t = self.tab()
        d = self.doc()
        env = next((e for e in d.envs() if e.start == a and e.end == b), None) if not isinstance(d.node_at(a), Env) else d.node_at(a)
        if env is None or not isinstance(env, Env):
            return self.source_dialog(a, b)
        top = [n for n in env.children if isinstance(n, Macro)]
        cap = next((m for m in top if m.name == "caption"), None)
        lab = next((m for m in top if m.name == "label"), None)
        pics = [m for m in env.walk() if isinstance(m, Macro) and m.name == "includegraphics"]
        w = QLineEdit(pics[0].opt[0].inner if len(pics) == 1 and pics[0].opt else "")
        c = QPlainTextEdit(cap.arg() if cap else "")
        c.setMaximumHeight(90)
        star = QCheckBox("Across both columns")
        star.setChecked(env.name.endswith("*"))
        fields = {"caption": ("Caption", c), "label": ("Label", QLineEdit(lab.arg() if lab else "")), "place": ("Position", QLineEdit(env.opt[0].inner if env.opt else "")), "star": ("", star)}
        if len(pics) == 1:
            fields["w"] = ("Image options", w)
        f = Form(self, "Figure", fields, ", ".join(m.arg() for m in pics))
        if f.exec() != QDialog.DialogCode.Accepted:
            return None
        s = f.get("caption").strip()
        if not F._balanced(s):
            return self.say("The braces in the caption do not match.", "warning")
        es = []
        txt = d.text
        if cap and s != cap.arg():
            g = cap.mand[-1]
            es.append(Edit(g.inner_start, g.inner_end, s))
        elif not cap and s:
            es.append(Edit(env.body_end, env.body_end, f"  \\caption{{{s}}}\n"))
        n = re.sub(r"[{}\\%#~\s,]", "", f.get("label"))
        if lab and n != lab.arg():
            g = lab.mand[-1]
            es.append(Edit(g.inner_start, g.inner_end, n) if n else Edit(lab.start, lab.end, ""))
        elif not lab and n:
            at = cap.end if cap else env.body_end
            es.append(Edit(at, at, f"\n  \\label{{{n}}}" if cap else f"  \\label{{{n}}}\n"))
        pl = re.sub(r"[^htbpH!]", "", f.get("place"))
        old = env.opt[0].inner if env.opt else ""
        if pl != old:
            es.append(Edit(env.opt[0].start, env.opt[0].end, f"[{pl}]" if pl else "") if env.opt else Edit(env.body_start, env.body_start, f"[{pl}]"))
        if len(pics) == 1 and f.get("w").strip() != (pics[0].opt[0].inner if pics[0].opt else ""):
            m, v = pics[0], f.get("w").strip()
            es.append(Edit(m.opt[0].start, m.opt[0].end, f"[{v}]" if v else "") if m.opt else Edit(m.mand[0].start, m.mand[0].start, f"[{v}]"))
        if star.isChecked() != env.name.endswith("*"):
            nn = env.name.rstrip("*") + ("*" if star.isChecked() else "")
            i, j = txt.find("{" + env.name + "}", env.start), txt.rfind("{" + env.name + "}", env.start, env.end)
            es += [Edit(i, i + len(env.name) + 2, "{" + nn + "}"), Edit(j, j + len(env.name) + 2, "{" + nn + "}")]
        if es:
            t.apply(es, (a, a))
        return None

    def paste_image(self, img) -> None:
        if not self.need_project():
            return
        from PySide6.QtGui import QImage

        img = QImage(img)
        base = (self.project.main or self.tab().path).parent / "figures"
        base.mkdir(exist_ok=True)
        k = 1
        while (f := base / f"pasted-{k}.png").exists():
            k += 1
        if img.save(str(f)):
            self.figure_dialog([f])

    def drop_files(self, ps: list[Path]) -> None:
        ps = [p for p in ps if p.exists()]
        pics = [p for p in ps if p.suffix.lower() in (*IMAGE_EXTS, ".tif", ".tiff")]
        if pics and self.tab() and self.tab().is_tex and self.project:
            return self.figure_dialog(pics)
        for p in ps:
            e = p.suffix.lower()
            if e in (".csv", ".tsv", ".xlsx", ".xlsm") and self.tab():
                self.import_table(p)
            elif e == ".zip" or p.is_dir():
                return self.open_path(p)
            elif p.is_file():
                self.open_path(p)
        return None

    # -- layout --
    def margins(self) -> None:
        q = [QLineEdit(x) for x in ("25mm", "25mm", "25mm", "25mm")]
        pap = combo([("Keep", ""), ("A4", "a4paper"), ("US Letter", "letterpaper"), ("A5", "a5paper")])
        d = Form(self, "Margins and paper", {"p": ("Paper", pap), "t": ("Top", q[0]), "b": ("Bottom", q[1]), "l": ("Left", q[2]), "r": ("Right", q[3])}, warn=F.controlled(self.cls(), "margins"))
        if d.exec():
            v = [d.get(k).strip() for k in "tblr"]
            if not all(re.fullmatch(r"[\d.]+\s*(mm|cm|in|pt|em)", x) for x in v):
                return self.say("Give each margin with a unit, for example 25mm.", "warning")
            self.main_do(F.margins, *v, d.get("p"))
        return None

    def header(self) -> None:
        f = {k: (n, QLineEdit(v)) for k, n, v in (("a", "Header left", "\\leftmark"), ("b", "Header centre", ""), ("c", "Header right", ""), ("d", "Footer left", ""), ("e", "Footer centre", "\\thepage"), ("f", "Footer right", ""))}
        d = Form(self, "Header and footer", f, "Text or LaTeX. \\thepage is the page number, \\leftmark the current section.", warn=F.controlled(self.cls(), "header"))
        if d.exec():
            v = [d.get(k) for k in "abcdef"]
            if not all(F._balanced(x) for x in v):
                return self.say("The braces do not match.", "warning")
            self.main_do(F.header_footer, tuple(v[:3]), tuple(v[3:]))
        return None

    def paragraph(self) -> None:
        d = Form(self, "Paragraphs", {"i": ("First line indent", QLineEdit("1.5em")), "s": ("Space between paragraphs", QLineEdit("0pt"))}, warn=F.controlled(self.cls(), "indent"))
        if d.exec():
            v = [d.get(k).strip() for k in "is"]
            if not all(re.fullmatch(r"[\d.]+\s*(mm|cm|in|pt|em|ex)( plus [\d.]+(pt|em|ex))?", x) for x in v):
                return self.say("Give lengths with a unit, for example 1.5em.", "warning")
            self.main_do(F.paragraphs, *v)
        return None

    def bib_style(self) -> None:
        """Change style and package, and say what else is needed."""
        p = self.project
        if not p or not p.main:
            return
        d = Form(self, "Citation style", {"s": ("Style", combo([(k, k) for k in refs.STYLES]))}, "Changes \\bibliographystyle and loads the citation package it needs.")
        if not d.exec():
            return
        style, pkg, opts = refs.STYLES[d.get("s")]
        doc = p.parsed(p.main)[0]
        pk = F.packages(doc)
        if "biblatex" in pk:
            return self.say("The project uses biblatex. Set the style in the options of the biblatex package.", "warning")
        m = next(((f, x) for f in p.tex_files() if (x := p.parsed(f)[0].macro("bibliographystyle"))), None)
        if not m:
            return self.say("The document has no \\bibliographystyle line yet. Insert the bibliography first.", "warning")
        es = []
        if pkg == "natbib":
            if "cite" in pk and pk["cite"].arg().strip() == "cite":
                es.append(Edit(pk["cite"].start, pk["cite"].end, f"\\usepackage[{opts}]{{natbib}}"))
            elif "natbib" in pk and pk["natbib"].arg().strip() == "natbib":
                es.append(Edit(pk["natbib"].start, pk["natbib"].end, f"\\usepackage[{opts}]{{natbib}}"))
            elif F.doc_class(doc) in ("elsarticle", "cas-sc", "cas-dc", "acmart"):
                pass
            else:
                es += F.ensure_package(doc, "natbib", opts)
        g = m[1].mand[-1]
        e = Edit(g.inner_start, g.inner_end, style)
        if m[0] == p.main:
            self.edit_file(p.main, [*es, e])
        else:
            self.edit_file(m[0], [e])
            self.edit_file(p.main, es)
        self.say(f"The reference list uses {style}. Build to see it." + (" Commands such as \\citet need natbib." if pkg == "cite" and "natbib" in pk else ""))
        return None

    def insert_bibliography(self) -> None:
        p = self.project
        if not p or not p.main:
            return
        if any(p.parsed(f)[1].bibs for f in p.tex_files()):
            return self.say("The document already has a bibliography.")
        bibs = [f for f in p.files() if f.suffix.lower() == ".bib"]
        name = Path(__import__("os").path.relpath(bibs[0], p.main.parent)).with_suffix("").as_posix() if bibs else "references"
        if not bibs:
            write_text(p.main.parent / "references.bib", "")
        d = p.parsed(p.main)[0]
        st = {"IEEEtran": "IEEEtran", "elsarticle": "elsarticle-num", "llncs": "splncs04", "acmart": "ACM-Reference-Format", "cas-sc": "cas-model2-names", "cas-dc": "cas-model2-names"}.get(self.cls(), "plain")
        at = d.document.body_end if d.document else len(d.text)
        self.edit_file(p.main, [Edit(at, at, f"\n\\bibliographystyle{{{st}}}\n\\bibliography{{{name}}}\n")])
        self.explorer.refresh()
        return None

    def toggle_numbering(self) -> None:
        t = self.tab()
        k, n = self.enclosing(*t.selection()) if t and t.is_tex else ("", None)
        if k != "math" or not isinstance(n, Env):
            return self.say("Put the cursor in a displayed formula first.")
        new = n.name[:-1] if n.name.endswith("*") else n.name + "*"
        if new.endswith("*") and "\\label" in n.src:
            return self.say("This formula has a label. Remove the label first.", "warning")
        a, b = t.text().find("{" + n.name + "}", n.start), t.text().rfind("{" + n.name + "}", n.start, n.end)
        es = [Edit(a, a + len(n.name) + 2, "{" + new + "}"), Edit(b, b + len(n.name) + 2, "{" + new + "}"), *F.ensure_package(self.doc(), "amsmath")]
        t.apply(es, (n.body_start, n.body_start))
        return self.want_packages()

    def open_url(self, u: str) -> None:
        QDesktopServices.openUrl(QUrl(u))
