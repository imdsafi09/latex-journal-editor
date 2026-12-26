# User guide

## 1. First start

The start page offers a new manuscript, a folder, a ZIP file, the converter and
two sample projects. Open a sample and press **F5** to see a finished PDF.

If no LaTeX is installed, choose **Install LaTeX**. *Compact* is enough for most
articles (about 300 MB to download) and adds packages when a paper needs them.
*Publishing* is larger (1.3 GB) and rarely needs anything more. Afterwards the
program works without internet.

A **project** is simply a folder. LaTeX Journal Editor adds two folders of its own:
`_build` (output of LaTeX, can be deleted) and `.galley` (settings, versions,
comments). Your files stay ordinary LaTeX files.

## 2. Writing

| View | Shortcut | What it is for |
|---|---|---|
| Source | Ctrl+1 | LaTeX with colours, completion and error marks |
| Visual | Ctrl+2 | Text with headings, formulas, tables and figures; no LaTeX needed |
| Hybrid | Ctrl+3 | Visual and source, next to the PDF |

There is only one document: the `.tex` file. The visual view changes just the
characters you edit. Commands it does not know are shown as grey blocks that
can be edited as LaTeX; they are never removed.

**Ribbon.** The buttons write LaTeX for you, in every view. If a journal class does not
allow something, such as changed margins in IEEEtran, a warning tells you first.

**Jump between text and PDF.** Ctrl+click in the PDF goes to the source. F7 in
the source shows the place in the PDF.

**Objects.** F4 opens the equation, table, figure or citation at the cursor in
its editor.

* *Equations:* type `x^2`, `a/b` or `\alpha` and a space. MathML, for example copied from a web
  page, can be pasted.
* *Tables:* merge cells, set widths, import CSV or Excel. **Tables > Widths** lists tables that are too wide and suggests ways to fix them. It
  never changes numbers.
* *Figures:* drop image files on the editor. Two or more images become parts (a), (b), and so on.

**Safety net.** Unsaved text is copied every 30 seconds and offered after a
crash. Versions are saved while you work; **Review > Versions** compares
and restores them.

## 3. Building the PDF

F5 builds. The program picks the LaTeX engine and the bibliography tool, and
repeats the run only when needed. **Problems** below the editor lists errors in plain
words; a click goes to the line. If a package is missing, the program asks
before it installs it.

**Projects from other people.** LaTeX files can contain harmful commands. New
projects are therefore *not trusted*: they cannot start programs, and
LaTeX may not write outside the project. Trust a project in **Build > Build settings**
only if you know where it comes from.

## 4. Moving a manuscript to another journal

**Journal Templates > Convert manuscript** (Ctrl+Alt+J).

1. **Choose** the manuscript (project, folder or ZIP) and the target: an entry
   of the library, or the template ZIP from the journal's website.
2. **Review the plan.** Every change is listed. Steps with a checkbox can be
   switched off.
3. **Convert.** The result is a new project next to the old one. The original
   is only read.
4. **Check the result.** The four pages show what you need to decide, the report,
   both sources side by side, and both PDFs side by side.

### How to read the content check

After the conversion, both papers are read again and compared.

* **same**: everything is there.
* **accounted for**: text has left the paper, and the report says which and
  where it went. Typical cases are "Manuscript received ..." and author
  biographies that the new template has no place for. Biographies, highlights and
  graphical abstracts are kept in the folder `extras`.
* **review**: something differs. Look at it before you submit.

*Text of each section, word for word* is the strictest test: the abstract and
every section must be in the new paper with the same words in the same order.

The converter does not write text. If the new journal wants something the
manuscript lacks, such as highlights, it appears under **To review**.

**Always read the new PDF before you submit it.** The check compares content. It
cannot judge whether a long equation looks good in a narrow column.

### Templates

**Journal Templates > Templates** downloads the classes that may be
shared. For IEEE Access, Springer Nature, Wiley, Taylor & Francis, MDPI and
Cambridge, open the publisher's page with the button, download the ZIP and
import it. Templates that are not in the list can be imported in the same way.

## 5. References

**References > Bibliography** edits the `.bib` file. Records come from a DOI or
a Crossref search, from BibTeX and RIS files, or from Zotero while it is
running. The program only stores what these sources return. Use the filter at the top right for
duplicates, incomplete entries and entries that are not cited.

## 6. Before submission

**Journal Templates > Check** (Ctrl+Alt+K) looks for missing
sections, broken references, small images, layout problems and more. Each
finding says where the rule comes from: the official template, the publisher's
guideline, or a general recommendation. Set page and word limits under
**Limits**.

**File > Make submission package** creates a ZIP with only the files the paper needs.

## 7. Working with others

* **Track changes** and **comments** are in the Review tab. *Make a PDF with marked changes* compares with
  an older version.
* **Git** (if installed): start a repository, commit and look at older commits in its panel. Push and pull
  are not built in; use Git itself.
* **Add a project file** (File menu) creates a small `.galley` file. A double-click on it opens the folder.

## 8. Assistant (optional)

Off by default. In **Settings > Assistant** choose Claude, another service with an
OpenAI-compatible address, or a model on your own computer. Before text goes
to a remote service, the program shows exactly what will be sent and asks for
permission, per project. Every answer is a proposal that you accept or reject.
The rest of the program does not need it.

With Claude, server-side fallbacks are switched on: if one model declines a request, another
Claude model may answer it. The default model needs 30-day data retention
at the provider.

## 9. Command line

```
latex-journal-editor build PROJECT
latex-journal-editor convert MANUSCRIPT TEMPLATE [-o FOLDER] [--plan]
latex-journal-editor check PROJECT [--template ID] [--report report.html]
latex-journal-editor pack PROJECT paper.zip
latex-journal-editor templates [--download ID] [--add FILE]
latex-journal-editor install-tex
latex-journal-editor doctor
```

## 10. Common shortcuts

| | |
|---|---|
| All commands | Ctrl+Shift+P |
| Build / stop | F5 / Shift+Esc |
| Next error | F8 |
| Find / replace / in all files | Ctrl+F / Ctrl+H / Ctrl+Shift+F |
| Equation / formula in the text | Ctrl+Shift+E / Ctrl+Shift+M |
| Table / figure | Ctrl+Shift+T / Ctrl+Shift+G |
| Citation / cross-reference | Ctrl+Shift+C / Ctrl+Shift+R |
| Edit the object at the cursor | F4 |
| Distraction-free | Ctrl+Shift+F11 |

All of them can be changed in **Settings > Shortcuts**.

## 11. Where things are, and how to remove them

Settings, templates, recovery copies and the private LaTeX are in
`%LOCALAPPDATA%\LaTeXJournalEditor`; the portable version uses its folder `data`. The uninstaller asks
whether to delete them. It does not touch your projects. If something goes
wrong, look at `errors.log` in that folder.

A conversion works on a copy of your manuscript in `conversions` in the same
folder. The copy is deleted when the assistant closes. If the computer crashed
during a conversion, the copy is deleted by the first conversion that starts
two days later or after that.

The program was first called Galley Studio. LaTeX Journal Editor is a separate
installation: remove Galley Studio first (Windows **Settings > Apps**) and answer
**No** when it asks whether to delete the settings. The new program takes them
over at its first start, with the LaTeX that Galley Studio downloaded. Projects and
`.galley` files work as before.
