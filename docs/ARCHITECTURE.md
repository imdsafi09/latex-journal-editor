# LaTeX Journal Editor: architecture

LaTeX Journal Editor is a desktop LaTeX editor whose centre is a manuscript conversion
engine. This document fixes the design decisions made before implementation, the
reasons for them, the acceptance criteria and the roadmap. Current status of
every requirement is tracked in [STATUS.md](STATUS.md).

## 1. The rule everything follows

**The LaTeX source is the only document.** Nothing in the application keeps a
second copy that is later written back out.

* The parser is lossless. It produces a tree whose nodes are spans `[start, end)`
  into the original text. It never re-serialises the text.
* Every change, whether from the ribbon, visual mode, a table dialog, a quick
  fix, the converter or an AI proposal, is a list of `Edit(start, end, text)`.
* Text that no edit covers is therefore byte-identical by construction. Custom
  macros and unknown environments cannot be lost, because nothing rewrites them.

This is also what makes conversion checkable. The converter moves verbatim
slices of the manuscript, and a separate module compares both sides afterwards.

## 2. Technology choices

| Concern | Choice | Reason |
|---|---|---|
| Desktop framework | Python 3.12+, PySide6 (LGPL) | Requested, mature docking, high-DPI |
| Code editor | `QPlainTextEdit` subclass | QScintilla has no PySide binding |
| PDF | pypdfium2 (PDFium, BSD/Apache) | PyMuPDF is AGPL; PDFium renders fast and extracts text |
| LaTeX parsing | Own lossless parser | pylatexenc and TexSoup do not guarantee byte-exact round trips |
| SyncTeX | Own reader | No process start per click; also works on moved projects |
| TeX distribution | Private TeX Live through `install-tl`/`tlmgr`; existing TeX Live or MiKTeX also supported | tlmgr gives file search, dependencies, backup and rollback |
| Metadata | SQLite and a content-addressed blob store | Snapshots deduplicate; atomic writes |
| Excel import | openpyxl (MIT) | |
| Packaging | PyInstaller one-folder and Inno Setup | One-folder starts faster and updates cleanly |

## 3. Layers

```
ui/            Qt only. No LaTeX knowledge beyond calling the layers below
 |
convert/  compliance/  biblio/  tables/  figures/  ai/  templates/
 |
build/  texenv/  project/
 |
latex/         parser, edits, structure, math tree. Pure functions
 |
core/          paths, settings, process control, diagnostics
```

Only `ui/` imports Qt. Everything under it runs headless, is used by the
command line (`latex-journal-editor convert ...`) and is tested without a display.

| Component in the brief | Module |
|---|---|
| Editor engine | `ui/editor.py` |
| Visual formatting engine | `latex/format.py`, `ui/visual.py` |
| LaTeX parser | `latex/parser.py` |
| Compilation engine | `build/engine.py`, `build/logparse.py` |
| PDF preview engine | `ui/pdfview.py`, `build/synctex.py` |
| Package manager | `texenv/` |
| Journal template manager | `templates/` |
| Manuscript conversion engine | `convert/` |
| Reference manager | `biblio/` |
| Compliance checker | `compliance/` |
| Project manager | `project/` |
| Optional AI layer | `ai/` |

## 4. Manuscript conversion strategy

```
source project -> Manuscript (semantic parts, each a verbatim slice)
target template -> TemplateProfile (facts, each with file:line evidence)
both -> Plan (items the user can read and switch off)
plan -> new project directory -> compile / repair loop -> integrity check -> report -> ZIP
```

* **Template analysis works on unseen templates.** It reads what the class file
  defines and what the sample article uses. Class names are never the only
  source of a fact. Known classes only raise confidence.
* **Front matter goes through a neutral model** (title, authors, affiliations,
  marks, emails, ORCID, roles). One reader and one writer per *dialect*, so N
  journals need N+N pieces and not N x N. When no dialect matches, the writer is
  inferred from the commands in the template's sample.
* **The body is moved verbatim**, then adjusted by named, individually reported
  transforms (for example `IEEEPARstart`, citation commands, appendix form).
* **Repair is rule-based.** The build log drives a closed list of repairs.
  Every applied repair goes into the report.
* **Nothing is invented.** A field the target wants and the manuscript lacks
  becomes a visible review item, never made-up text.
* **Integrity check is independent of the converter.** It parses source and
  result again and compares words, numbers, equations, citations, labels,
  table cells, bibliography entries and image hashes.

## 5. Security

Imported projects are untrusted until the user trusts them.

* Shell escape is off. It can only be enabled per trusted project.
* `latexmkrc` files are Perl code, so they are never read for untrusted projects.
* TeX runs with `openin_any`/`openout_any` set to paranoid (TeX Live).
* Every TeX process runs in a Windows Job Object: the whole tree dies on cancel
  or timeout, with a memory and process limit.
* Archives are checked for path traversal, links, size and entry count.
* AI is off by default. Sending text to a remote provider needs consent per
  project, and the exact text is shown first. Keys live in Windows Credential
  Manager.

Trust, shell escape, extra TeX options and the consent for the assistant are
stored in the data folder of the program, by project path. They are never read
from the project, so an archive cannot declare itself trusted.

Known limit: LuaLaTeX can *read* files outside the project through Lua. It
cannot write or delete them, start programs or use the network (tests in
`tests/test_safety.py`).

## 6. Acceptance criteria

1. Parsing any input and joining the tokens returns the input, byte for byte.
2. Loading a document in visual mode and saving without changes gives no diff.
3. IEEE to Elsevier and Elsevier to IEEE sample conversions compile without
   errors, and the integrity check reports zero lost words, numbers, equations,
   citations, labels and images.
4. An unseen template (not in the built-in catalogue) is analysed and converted
   to a compiling result, or its gaps are listed for review.
5. The original project is unchanged after conversion (hash comparison).
6. A build can be cancelled, times out, and leaves no child process.
7. The packaged application starts and compiles on a machine without Python or TeX.
8. No button without behaviour. Unfinished work is listed in STATUS.md.

## 7. Roadmap

| Phase | Content |
|---|---|
| 1 | Parser, edits, project loading, safe archives |
| 2 | TeX environment, build engine, log and SyncTeX readers |
| 3 | Conversion engine, template library, integrity check |
| 4 | Bibliography, compliance, snapshots, review, AI layer |
| 5 | Interface: editor, ribbon, PDF, visual and hybrid modes, dialogs |
| 6 | Conversion tests with real publisher classes, benchmarks |
| 7 | Executable, installers, wheel, documentation |
