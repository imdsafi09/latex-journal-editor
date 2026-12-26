"""Commands and the ribbon that shows them."""

from __future__ import annotations

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QMenu, QToolButton, QWidget, QWidgetAction

from ..latex import format as F
from ..latex import symbols as S
from . import theme
from .dialogs import STRUCTURES
from .ribbon import COLORS, LIGHTS, Button, Ribbon, color_menu, drop


def commands(w) -> None:
    a = w.cmd.add
    act = lambda name: lambda: w.focus_do(name)
    # files
    a("new", "New manuscript...", "mdi6.file-star-outline", w.new_project, "Ctrl+N", "Start from a journal template")
    a("open", "Open file...", "mdi6.file-outline", w.open_file_dialog, "Ctrl+O")
    a("open_folder", "Open project folder...", "mdi6.folder-open-outline", w.open_folder_dialog, "Ctrl+Shift+O")
    a("import", "Import ZIP project...", "mdi6.zip-box-outline", w.import_zip, "", "Unpack an Overleaf or journal ZIP into a new folder")
    a("save", "Save", "mdi6.content-save-outline", w.save, "Ctrl+S")
    a("save_all", "Save all", "mdi6.content-save-all-outline", w.save_all, "Ctrl+Shift+S")
    a("save_as", "Save as...", "mdi6.content-save-edit-outline", w.save_as)
    a("close_tab", "Close file", "mdi6.close", w.close_tab, "Ctrl+W")
    a("close_project", "Close project", "mdi6.folder-remove-outline", w.close_project)
    a("export_zip", "Export project as ZIP...", "mdi6.archive-arrow-down-outline", w.export_zip, "", "All project files without build output")
    a("submit", "Make submission package...", "mdi6.package-variant-closed", w.submission, "", "Only the files the journal needs")
    a("project_file", "Add a project file to the folder", "mdi6.file-star-outline", lambda: w.project_file(), "", "A double click on it in Explorer opens the project")
    a("as_template", "Save project as template...", "mdi6.bookmark-plus-outline", w.save_as_template)
    a("quit", "Exit", "mdi6.exit-to-app", w.close, "Ctrl+Q")
    # edit
    a("undo", "Undo", "mdi6.undo", w.undo, "Ctrl+Z")
    a("redo", "Redo", "mdi6.redo", w.redo, "Ctrl+Y|Ctrl+Shift+Z")
    a("cut", "Cut", "mdi6.content-cut", act("cut"))
    a("copy", "Copy", "mdi6.content-copy", act("copy"))
    a("paste", "Paste", "mdi6.content-paste", act("paste"))
    a("find", "Find", "mdi6.magnify", lambda: w.find(False), "Ctrl+F")
    a("replace", "Replace", "mdi6.find-replace", lambda: w.find(True), "Ctrl+H")
    a("find_all", "Find in all files", "mdi6.file-search-outline", w.find_all, "Ctrl+Shift+F")
    a("goto", "Go to line...", "mdi6.arrow-right-bottom", w.goto_dialog, "Ctrl+G")
    a("palette", "All commands...", "mdi6.console-line", w.palette_, "Ctrl+Shift+P")
    a("comment_lines", "Comment lines on or off", "mdi6.percent-outline", w.comment_lines, "Ctrl+/")
    # text
    for id, t, ic, k in (("bold", "Bold", "mdi6.format-bold", "Ctrl+B"), ("italic", "Italic", "mdi6.format-italic", "Ctrl+I"), ("underline", "Underline", "mdi6.format-underline", "Ctrl+U"), ("typewriter", "Typewriter", "mdi6.code-tags", ""), ("smallcaps", "Small capitals", "mdi6.format-letter-case-upper", "")):
        a(id, t, ic, lambda id=id: w.fmt(id), k)
    a("strike", "Strikethrough", "mdi6.format-strikethrough", lambda: w.do(F.inline, "sout"))
    a("super", "Superscript", "mdi6.format-superscript", lambda: w.sub_super("textsuperscript"))
    a("sub", "Subscript", "mdi6.format-subscript", lambda: w.sub_super("textsubscript"))
    a("clear", "Clear formatting", "mdi6.format-clear", w.clear_format, "Ctrl+Space")
    a("bullets", "Bulleted list", "mdi6.format-list-bulleted", lambda: w.do(F.make_list, "itemize"), "Ctrl+Shift+L")
    a("numbers", "Numbered list", "mdi6.format-list-numbered", lambda: w.do(F.make_list, "enumerate"), "Ctrl+Shift+N")
    a("item", "New list item", "mdi6.playlist-plus", lambda: w.do(F.new_item), "Ctrl+Shift+I")
    for id, t in (("left", "Align left"), ("center", "Centre"), ("right", "Align right"), ("justify", "Justify")):
        a("al_" + id, t, f"mdi6.format-align-{id}", lambda id=id: w.do(F.align, id))
    a("promote", "Raise the heading level", "mdi6.format-indent-decrease", lambda: w.do(F.shift_heading, -1), "Alt+Shift+Left")
    a("demote", "Lower the heading level", "mdi6.format-indent-increase", lambda: w.do(F.shift_heading, 1), "Alt+Shift+Right")
    # insert
    a("table", "Table", "mdi6.table-plus", w.table_dialog, "Ctrl+Shift+T", "New table, or the one at the cursor")
    a("figure", "Figure", "mdi6.image-plus", w.figure_dialog, "Ctrl+Shift+G", "One image or several parts")
    a("equation", "Equation", "mdi6.function-variant", w.equation, "Ctrl+Shift+E", "New formula, or the one at the cursor")
    a("inline_math", "Formula in the text", "mdi6.variable", lambda: w.equation("$"), "Ctrl+Shift+M")
    a("align_math", "Aligned equations", "mdi6.format-align-middle", lambda: w.equation("align"))
    a("gather_math", "Several centred equations", "mdi6.format-align-center", lambda: w.equation("gather"))
    a("paste_math", "Paste formula", "mdi6.clipboard-text-outline", w.paste_math, "Ctrl+Shift+V", "MathML from Word, a web page or MathType, or LaTeX")
    a("number_math", "Equation number on or off", "mdi6.numeric", w.toggle_numbering)
    a("edit_here", "Edit the object at the cursor", "mdi6.pencil-outline", w.edit_here, "F4", "Formula, table or figure")
    a("link", "Hyperlink", "mdi6.link-variant", w.link, "Ctrl+K")
    a("xref", "Cross-reference", "mdi6.arrow-decision-outline", w.xref, "Ctrl+Shift+R")
    a("label", "Label", "mdi6.label-outline", w.label_here)
    a("cite", "Citation", "mdi6.format-quote-close", w.cite, "Ctrl+Shift+C")
    a("footnote", "Footnote", "mdi6.format-superscript", lambda: w.do(F.footnote))
    a("pagebreak", "Page break", "mdi6.format-page-break", lambda: w.do(F.insert, "\\newpage", block=True))
    a("clearpage", "Page break after placing all figures", "mdi6.page-next-outline", lambda: w.do(F.insert, "\\clearpage", block=True))
    a("colbreak", "Column break", "mdi6.format-columns", w.column_break)
    a("linebreak", "Line break", "mdi6.keyboard-return", lambda: w.do(F.insert, "\\\\\n"))
    a("quote", "Block quotation", "mdi6.format-quote-open", lambda: w.wrap("quote"))
    a("listing", "Code listing", "mdi6.code-braces", lambda: w.wrap("lstlisting", ("listings",)))
    a("input", "Include a file...", "mdi6.file-link-outline", w.include_dialog)
    a("newsection", "New section", "mdi6.format-header-1", lambda: w.do(F.insert, "\\section{}", 9, block=True))
    # layout
    a("margins", "Margins and paper", "mdi6.page-layout-body", w.margins)
    a("header", "Header and footer", "mdi6.page-layout-header-footer", w.header)
    a("paragraph", "Paragraphs", "mdi6.format-pilcrow", w.paragraph)
    a("col1", "Single column", "mdi6.format-align-justify", lambda: w.main_do(F.columns, 1))
    a("col2", "Two columns", "mdi6.format-columns", lambda: w.main_do(F.columns, 2))
    a("lineno", "Line numbers for reviewers", "mdi6.format-list-numbered", w.line_numbers)
    # references
    a("bibman", "Bibliography", "mdi6.bookshelf", w.bibliography, "Ctrl+Shift+B", "Entries, DOI lookup, import, duplicates")
    a("bibstyle", "Citation style", "mdi6.format-list-text", w.bib_style)
    a("insbib", "Insert reference list", "mdi6.playlist-plus", w.insert_bibliography)
    a("toc", "Table of contents", "mdi6.table-of-contents", lambda: w.do(F.insert, "\\tableofcontents", block=True))
    a("lof", "List of figures", "mdi6.image-multiple-outline", lambda: w.do(F.insert, "\\listoffigures", block=True))
    a("lot", "List of tables", "mdi6.table-multiple", lambda: w.do(F.insert, "\\listoftables", block=True))
    a("goto_def", "Go to definition", "mdi6.arrow-top-right", w.goto_definition, "F12", "Label, reference, citation or file at the cursor")
    # tables and figures
    a("table_import", "Import from Excel or CSV", "mdi6.file-excel-outline", w.import_table)
    a("table_check", "Check table widths", "mdi6.arrow-expand-horizontal", w.check_tables, "", "Find tables that are wider than the column")
    a("fig_check", "Check images", "mdi6.image-search-outline", w.check_images, "", "Resolution, format, missing and unused images")
    a("fig_unused", "Unused images", "mdi6.image-off-outline", w.unused_images)
    a("fig_svg", "Convert SVG to PDF...", "mdi6.svg", w.convert_svg)
    # review
    a("comment", "Comment", "mdi6.comment-plus-outline", w.add_comment, "Ctrl+Alt+M")
    a("track", "Track changes", "mdi6.file-document-edit-outline", lambda on: w.review_panel.track.setChecked(on), "", "", True)
    a("next_change", "Next change", "mdi6.arrow-down", lambda: w.next_mark(1), "Alt+Down")
    a("prev_change", "Previous change", "mdi6.arrow-up", lambda: w.next_mark(-1), "Alt+Up")
    a("marked", "Make a PDF with marked changes", "mdi6.file-compare", w.marked_pdf)
    a("save_version", "Save version", "mdi6.camera-outline", lambda: w.history_panel.take(), "Ctrl+Alt+S")
    a("compare_files", "Compare two files...", "mdi6.compare-horizontal", w.compare_files)
    a("count", "Word count", "mdi6.counter", w.word_count)
    # journals
    a("convert", "Convert to another journal", "mdi6.file-swap-outline", w.convert, "Ctrl+Alt+J", "Makes a separate project; your manuscript stays as it is")
    a("templates", "Template library", "mdi6.view-grid-outline", w.templates)
    a("check", "Check for the journal", "mdi6.clipboard-check-outline", w.check_journal, "Ctrl+Alt+K")
    a("export_check", "Export the check report...", "mdi6.export", w.export_check)
    a("journal", "Journal and limits...", "mdi6.tune-variant", w.journal_settings)
    # build
    a("build", "Build", "mdi6.play", w.build, "F5|Ctrl+Return", "Save and make the PDF")
    a("rebuild", "Build from scratch", "mdi6.refresh", lambda: w.build(True), "Shift+F5")
    a("stop", "Stop", "mdi6.stop", w.stop_build, "Shift+Escape")
    a("auto", "Build automatically", "mdi6.autorenew", w.set_auto, "", "Build after each change", True)
    a("clean", "Remove build files", "mdi6.broom", w.clean)
    a("next_error", "Next error", "mdi6.alert-circle-outline", w.next_error, "F8")
    a("log", "Build log", "mdi6.text-box-outline", lambda: w.show_dock("log"))
    a("build_settings", "Build settings...", "mdi6.cog-outline", w.build_settings)
    a("to_pdf", "Show in PDF", "mdi6.file-search-outline", w.sync_forward, "Ctrl+Alt+F|F7", "Jump to the cursor's place in the PDF")
    a("open_pdf", "Open PDF in another program", "mdi6.open-in-new", w.open_pdf)
    a("save_pdf", "Save PDF as...", "mdi6.file-pdf-box", w.save_pdf)
    # tools
    a("packages", "LaTeX packages", "mdi6.package-variant", w.packages)
    a("install_tex", "Install LaTeX...", "mdi6.download-outline", w.install_tex)
    a("ai", "Assistant", "mdi6.creation-outline", lambda: w.show_dock("ai"), "", "Optional; asks before it sends anything")
    a("git", "Git", "mdi6.source-branch", lambda: w.show_dock("git"))
    a("history", "Version history", "mdi6.history", lambda: w.show_dock("history"))
    a("settings", "Settings", "mdi6.cog-outline", w.settings_dialog, "Ctrl+,")
    a("update", "Look for updates", "mdi6.update", lambda: w.check_update(True))
    a("samples", "Open a sample project", "mdi6.flask-outline", w.open_sample)
    a("about", "About LaTeX Journal Editor", "mdi6.information-outline", w.about)
    # view
    a("source", "Source", "mdi6.code-tags", lambda: w.mode("source"), "Ctrl+1")
    a("visual", "Visual", "mdi6.eye-outline", lambda: w.mode("visual"), "Ctrl+2")
    a("hybrid", "Hybrid", "mdi6.view-split-vertical", lambda: w.mode("hybrid"), "Ctrl+3")
    a("split", "Split editor", "mdi6.view-split-vertical", w.split, "Ctrl+\\", "Two places of the same file", True)
    a("pdf", "PDF", "mdi6.file-pdf-box", lambda on: w.docks["pdf"].setVisible(on), "Ctrl+4", "", True)
    a("dark", "Dark theme", "mdi6.weather-night", w.set_dark, "", "", True)
    a("full", "Full screen", "mdi6.fullscreen", w.full, "F11")
    a("focus", "Distraction-free", "mdi6.target", w.focus_mode, "Ctrl+Shift+F11", "Only the text. Esc returns")
    a("zoom_in", "Larger text", "mdi6.format-font-size-increase", lambda: w.zoom(1), "Ctrl+=|Ctrl++")
    a("zoom_out", "Smaller text", "mdi6.format-font-size-decrease", lambda: w.zoom(-1), "Ctrl+-")
    a("next_tab", "Next file", "mdi6.chevron-right", lambda: w.step_tab(1), "Ctrl+Tab")
    a("prev_tab", "Previous file", "mdi6.chevron-left", lambda: w.step_tab(-1), "Ctrl+Shift+Tab")
    for x in ("source", "visual", "hybrid"):
        w.cmd[x].setCheckable(True)
    g = QActionGroup(w)
    for x in ("source", "visual", "hybrid"):
        g.addAction(w.cmd[x])
    for x in ("bold", "italic", "underline", "typewriter"):
        w.cmd[x].setCheckable(True)
    w.cmd["source"].setChecked(True)


def menu(w, items: list) -> QMenu:
    m = QMenu(w)
    for x in items:
        if x is None:
            m.addSeparator()
        elif isinstance(x, str):
            m.addAction(w.cmd[x])
        else:
            m.addAction(x[0], x[1])
    return m


class GridPick(QMenu):
    """Choose rows and columns by pointing."""

    def __init__(self, w):
        super().__init__(w)
        q = QWidget()
        g = QGridLayout(q)
        g.setSpacing(2)
        self.lab = QLabel("Table")
        g.addWidget(self.lab, 0, 0, 1, 8)
        self.b = {}
        for r in range(1, 9):
            for c in range(1, 9):
                b = QToolButton()
                b.setFixedSize(20, 18)
                b.setAccessibleName(f"{r} rows, {c} columns")
                b.clicked.connect(lambda _=False, r=r, c=c: (self.close(), w.quick_table(r, c)))
                b.enterEvent = lambda e, r=r, c=c: self.show_size(r, c)
                g.addWidget(b, r, c - 1)
                self.b[r, c] = b
        a = QWidgetAction(self)
        a.setDefaultWidget(q)
        self.addAction(a)
        self.addAction(w.cmd["table_import"])
        self.show_size(0, 0)

    def show_size(self, r: int, c: int) -> None:
        self.lab.setText(f"{r} rows, {c} columns" if r else "Point at the size")
        for (i, j), b in self.b.items():
            b.setStyleSheet(f"QToolButton {{ border: 1px solid {theme.C['line']}; border-radius: 2px; background: {theme.C['select'] if i <= r and j <= c else theme.C['surface']}; }}")


def symbols_menu(w, names: list[str]) -> QMenu:
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon, QPixmap

    from . import mathview

    m = QMenu(w)
    done = []

    def fill() -> None:  # drawn when it is opened for the first time
        if done:
            return
        done.append(1)
        q = QWidget()
        g = QGridLayout(q)
        g.setSpacing(1)
        row = 0
        for n in names:
            lab = QLabel(n)
            lab.setObjectName("dim")
            g.addWidget(lab, row, 0, 1, 14)
            row += 1
            its = [(t, s) for _, t, s in STRUCTURES] if n == "Structures" else [(k, k) for k in S.CATEGORIES[n]]
            for i, (t, s) in enumerate(its):
                b = QToolButton()
                img, _ = mathview.render(s, 16, None, None, w.devicePixelRatioF())
                b.setIcon(QIcon(QPixmap.fromImage(img)))
                b.setIconSize(QSize(26, 24))
                b.setFixedSize(32, 28)
                b.setToolTip(t)
                b.setAccessibleName(t)
                b.clicked.connect(lambda _=False, t=t: (m.close(), w.symbol(t)))
                g.addWidget(b, row + i // 14, i % 14)
            row += (len(its) + 13) // 14
        a = QWidgetAction(m)
        a.setDefaultWidget(q)
        m.addAction(a)

    m.aboutToShow.connect(fill)
    m.addSeparator()
    return m


def ribbon(w) -> Ribbon:
    r = Ribbon()
    c = w.cmd
    fm = menu(w, ["new", "open", "open_folder", "import", None])
    w.recent_menu = fm.addMenu("Recent")
    for x in (None, "save", "save_all", "save_as", None, "export_zip", "submit", "save_pdf", "project_file", "as_template", None, "samples", "settings", "update", "about", None, "close_tab", "close_project", "quit"):
        fm.addSeparator() if x is None else fm.addAction(c[x])
    fb = drop("File", "mdi6.menu", fm, text=True)
    r.left.addWidget(fb)
    for x in ("save", "undo", "redo"):
        r.left.addWidget(Button(c[x]))
    for x in ("source", "visual", "hybrid", "build", "palette"):
        r.right.addWidget(Button(c[x], label=x != "palette"))

    def cb(items, fn, width: int, tip: str) -> QComboBox:
        x = QComboBox()
        for t, d in items:
            x.addItem(t, d)
        x.setFixedWidth(width)
        x.setToolTip(tip)
        x.setAccessibleName(tip)
        x.activated.connect(lambda i: fn(x.itemData(i)))
        return x

    # Home
    p = r.page("Home")
    g = p.group("Clipboard")
    g.large(c["paste"], menu=menu(w, ["paste", "paste_math"]))
    g.small(c["cut"])
    g.small(c["copy"])
    g = p.group("Text")
    w.fam = cb([("Text font", ""), ("Roman", "roman"), ("Sans serif", "sans"), ("Typewriter", "typewriter"), ("Small capitals", "smallcaps"), ("Emphasis", "emph")], lambda d: (d and w.fmt(d), w.fam.setCurrentIndex(0)), 120, "Font of the selection")
    w.size = cb([("Text size", "")] + [(s, s) for s in F.SIZES], lambda d: (d and w.do(F.size, d), w.size.setCurrentIndex(0)), 110, "Size of the selection")
    ink = drop("Text colour", "mdi6.format-color-text", color_menu(w, COLORS, lambda x: w.do(F.color, x)))
    hl = drop("Highlight", "mdi6.marker", color_menu(w, LIGHTS, lambda x: w.do(F.color, x, True)))
    g.rows([w.fam, w.size], [c["bold"], c["italic"], c["underline"], c["strike"], c["sub"], c["super"], ink, hl, c["clear"]])
    g = p.group("Paragraph")
    sp = QMenu(w)
    for t, f in (("Single", 1), ("1.15", 1.15), ("1.5", 1.5), ("Double", 2)):
        sp.addAction(t, lambda f=f: w.main_do(F.line_spacing, f))
    g.rows([c["bullets"], c["numbers"], c["item"], c["promote"], c["demote"]], [c["al_left"], c["al_center"], c["al_right"], c["al_justify"], drop("Line spacing", "mdi6.format-line-spacing", sp), c["paragraph"]])
    g = p.group("Heading")
    w.head = cb([("Text", ""), ("Section", "section"), ("Subsection", "subsection"), ("Subsubsection", "subsubsection"), ("Paragraph", "paragraph")], lambda d: w.do(F.heading, d), 130, "Style of the paragraph")
    g.rows([w.head], [c["newsection"], c["label"], c["comment_lines"]])
    g = p.group("Insert")
    for x in ("equation", "table", "figure", "cite", "xref"):
        g.large(c[x])
    g = p.group("Find")
    g.large(c["find"])
    g.small(c["replace"], True)
    g.small(c["find_all"], True)

    # Insert
    p = r.page("Insert")
    g = p.group("Objects")
    g.large(c["table"], menu=GridPick(w))
    g.large(c["figure"])
    g.large(c["equation"], menu=menu(w, ["equation", "inline_math", "align_math", "gather_math", "paste_math"]))
    g.small(c["listing"], True)
    g.small(c["quote"], True)
    g = p.group("References")
    for x in ("cite", "xref", "footnote", "link", "label"):
        g.large(c[x])
    g = p.group("Structure")
    g.large(c["newsection"], "Section")
    g.small(c["input"], True)
    g.small(c["toc"], True)
    g = p.group("Breaks")
    for x in ("pagebreak", "colbreak", "clearpage", "linebreak"):
        g.small(c[x], True)
    g = p.group("Symbols")
    g.row.addWidget(drop("Symbols", "mdi6.omega", symbols_menu(w, ["Greek", "Operators", "Relations", "Arrows"]), "In text they are put in a formula", True))

    # Layout
    p = r.page("Layout")
    g = p.group("Page")
    g.large(c["margins"], "Margins")
    g.large(c["col1"], "One\ncolumn")
    g.large(c["col2"], "Two\ncolumns")
    g.large(c["header"], "Header")
    g = p.group("Main text")
    fonts = [("Class default", ""), ("Times (newtxtext)", "newtxtext"), ("Palatino (newpxtext)", "newpxtext"), ("Latin Modern", "lmodern"), ("Libertine", "libertine"), ("Helvetica", "helvet"), ("Charter", "charter")]
    mf = cb([("Main font", None), *fonts], lambda d: (d is not None and w.main_do(F.font_family, d), mf.setCurrentIndex(0)), 160, "Font of the whole document")
    ms = cb([("Main size", ""), ("10 pt", "10pt"), ("11 pt", "11pt"), ("12 pt", "12pt")], lambda d: (d and w.main_do(F.main_size, d), ms.setCurrentIndex(0)), 160, "Size of the whole document")
    g.rows([mf], [ms])
    g = p.group("Paragraphs")
    g.large(c["paragraph"], "Indent")
    g.row.addWidget(drop("Line\nspacing", "mdi6.format-line-spacing", sp, "", True))
    g.large(c["lineno"], "Line\nnumbers")
    g = p.group("Breaks")
    g.small(c["pagebreak"], True)
    g.small(c["colbreak"], True)

    # References
    p = r.page("References")
    g = p.group("Citations")
    g.large(c["cite"])
    g.large(c["bibman"])
    g.large(c["bibstyle"], "Style")
    g.large(c["insbib"], "Insert\nlist")
    g = p.group("Cross-references")
    g.large(c["xref"], "Reference")
    g.large(c["label"])
    g.large(c["footnote"])
    g.large(c["goto_def"], "Go to\ndefinition")
    g = p.group("Lists")
    for x in ("toc", "lof", "lot"):
        g.small(c[x], True)

    # Equations
    p = r.page("Equations")
    g = p.group("New")
    g.large(c["equation"], "Display")
    g.large(c["inline_math"], "In text")
    g.large(c["align_math"], "Aligned")
    g.large(c["gather_math"], "Centred\nlines")
    g.large(c["paste_math"], "Paste")
    g = p.group("At the cursor")
    g.large(c["edit_here"], "Edit")
    g.large(c["number_math"], "Number")
    g = p.group("Symbols")
    for t, ic, ns in (("Structures", "mdi6.division-box", ["Structures"]), ("Greek", "mdi6.alpha", ["Greek"]), ("Operators", "mdi6.plus-minus-variant", ["Operators", "Large operators"]), ("Relations", "mdi6.not-equal-variant", ["Relations", "Logic and sets"]), ("Arrows", "mdi6.arrow-right-thin", ["Arrows"]), ("Other", "mdi6.infinity", ["Other"])):
        g.row.addWidget(drop(t, ic, symbols_menu(w, ns), "", True))

    # Tables
    p = r.page("Tables")
    g = p.group("New")
    g.large(c["table"], "Table", GridPick(w))
    g.large(c["table_import"], "Excel\nor CSV")
    g = p.group("At the cursor")
    g.large(c["edit_here"], "Edit")
    g = p.group("Check")
    g.large(c["table_check"], "Widths")

    # Figures
    p = r.page("Figures")
    g = p.group("New")
    g.large(c["figure"])
    g = p.group("At the cursor")
    g.large(c["edit_here"], "Edit")
    g = p.group("Images")
    g.large(c["fig_check"], "Check")
    g.large(c["fig_unused"], "Unused")
    g.large(c["fig_svg"], "SVG to\nPDF")

    # Review
    p = r.page("Review")
    g = p.group("Comments")
    g.large(c["comment"])
    g = p.group("Changes")
    g.large(c["track"], "Track")
    g.small(c["prev_change"], True)
    g.small(c["next_change"], True)
    g.large(c["marked"], "Marked\nPDF")
    g = p.group("Compare")
    g.large(c["history"], "Versions")
    g.large(c["save_version"], "Save\nversion")
    g.large(c["compare_files"], "Files")
    g = p.group("Text")
    g.large(c["count"], "Word\ncount")

    # Journals
    p = r.page("Journal Templates")
    g = p.group("Convert")
    g.large(c["convert"], "Convert\nmanuscript")
    g = p.group("Library")
    g.large(c["templates"], "Templates")
    g.large(c["new"], "New from\ntemplate")
    g.large(c["as_template"], "Save as\ntemplate")
    g = p.group("Submission")
    g.large(c["check"], "Check")
    g.large(c["journal"], "Limits")
    g.large(c["export_check"], "Export\nreport")
    g.large(c["submit"], "Submission\npackage")

    # Build
    p = r.page("Build")
    g = p.group("Build")
    g.large(c["build"])
    g.large(c["stop"])
    g.large(c["auto"], "Automatic")
    g.small(c["rebuild"], True)
    g.small(c["clean"], True)
    g = p.group("Engine")
    w.engine = cb([("Automatic", "auto"), ("pdfLaTeX", "pdflatex"), ("XeLaTeX", "xelatex"), ("LuaLaTeX", "lualatex")], w.set_engine, 130, "TeX engine")
    w.bibtool = cb([("Bibliography: automatic", "auto"), ("BibTeX", "bibtex"), ("Biber", "biber"), ("None", "none")], w.set_bibtool, 170, "Bibliography program")
    g.rows([w.engine, w.bibtool], [c["build_settings"]])
    g = p.group("Result")
    g.large(c["next_error"], "Next\nerror")
    g.large(c["log"], "Log")
    g.large(c["to_pdf"], "Show in\nPDF")
    g.small(c["open_pdf"], True)
    g.small(c["save_pdf"], True)

    # Tools
    p = r.page("Tools")
    g = p.group("LaTeX")
    g.large(c["packages"], "Packages")
    g.large(c["install_tex"], "Install\nLaTeX")
    g = p.group("Project")
    g.large(c["history"], "Versions")
    g.large(c["git"])
    g.large(c["find_all"], "Search\nfiles")
    g.large(c["export_zip"], "Export\nZIP")
    g = p.group("Help")
    g.large(c["ai"])
    g.large(c["palette"], "Commands")
    g.large(c["settings"])
    g.large(c["update"], "Updates")

    # View
    p = r.page("View")
    g = p.group("Editor")
    for x in ("source", "visual", "hybrid", "split"):
        g.large(c[x])
    g = p.group("Panels")
    pm = QMenu(w)
    for d in w.docks.values():
        pm.addAction(d.toggleViewAction())
    g.large(c["pdf"])
    g.row.addWidget(drop("Panels", "mdi6.dock-window", pm, "", True))
    w.ws_menu = QMenu(w)
    w.ws_menu.aboutToShow.connect(w.fill_workspaces)
    g.row.addWidget(drop("Workspaces", "mdi6.view-dashboard-outline", w.ws_menu, "", True))
    g = p.group("Window")
    g.large(c["full"], "Full\nscreen")
    g.large(c["focus"], "Distraction-\nfree")
    g.large(c["dark"], "Dark")
    g = p.group("Zoom")
    g.small(c["zoom_in"], True)
    g.small(c["zoom_out"], True)
    return r


__all__ = ["commands", "menu", "ribbon"]
