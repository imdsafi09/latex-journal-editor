# Status of version 0.1.0

What works, how it was checked, and what is missing. "Tested" means an
automatic test or a check on the finished program, on Windows 11 with TeX Live 2026.

## Missing or limited

| Topic | State |
|---|---|
| Real manuscripts | All conversions were tested with two synthetic sample papers and small made-up documents, not with papers from real authors. Expect surprises with unusual macros. The content check reports lost text |
| IEEE Access, Springer Nature (sn-jnl), Wiley, Taylor & Francis, MDPI, Cambridge | **Not tested.** Their classes may only be downloaded from the publisher. The library links to the page, and the converter has rules for them, but no conversion was run with the real files |
| Wide equations | Going from one column to two, a long equation can be wider than the column. The program reports it and does not break equations by itself |
| Word equations | Formulas can be pasted as LaTeX or MathML. The format that Word puts on the clipboard (OMML) is not read |
| Git | Start, commit, history and comparison. No push, pull or branches |
| LuaLaTeX and untrusted projects | A document can read files outside its project through Lua. It cannot write or delete them, start programs or use the network. pdfLaTeX and XeLaTeX cannot read outside either |
| MiKTeX | Found and used. The automatic tests run with TeX Live only |
| Larger "Publishing" TeX Live | Offered, but only the compact set was installed and tested from start to end |
| Installing the offline version over an older one | Replaces its LaTeX. Packages that you added must be installed again; the program asks when a paper needs them |
| Assistant | Tested with stand-in servers. No request was sent to a paid service |
| Zotero | Tested with a stand-in for its local interface, not with Zotero itself |
| Program updates | Tested with a local server. There is no public release yet, so the update search finds nothing |
| Code signing | The files are not signed. Windows SmartScreen can warn |
| Windows 10, a freshly installed Windows, several monitors | Not tested. The program was started without Python and TeX on the path, on the computer where it was built |
| Linux, macOS | Not supported. Much of the code is portable, but nothing was tried there |

The program was called Galley Studio until December 2026. Folders and files named
`.galley` keep that name, so that older projects still open.

## What works

| Part of the brief | State | Checked by |
|---|---|---|
| 1 Editor: tabs, colours, completion, live errors, split view, outline, find with regular expressions, autosave, versions, crash recovery, themes, shortcuts | Done | `test_gui.py`, `test_project.py` |
| 1 SyncTeX in both directions | Done | `test_build.py` |
| 2 Private LaTeX, package search, install with dependencies, updates, going back to an older version, conflicts, old commands, recorded versions per project | Done | `test_packages.py`, checks by hand |
| 2 pdfLaTeX, XeLaTeX, LuaLaTeX, BibTeX, Biber, latexmk, MakeIndex, glossaries | Done | `test_build.py` |
| 3 Ribbon; warnings when a class does not allow a format | Done | `test_format.py`; every command is run in all three views |
| 4 Source, visual and hybrid view on one document | Done | Random typing, compared with the source after each step |
| 5 Conversion: plan, new project, repair, build, content check, report, ZIP, comparison of source and pages | Done for the journals below | `test_convert.py` |
| 6 Template library with versions, notes, import, download | Done | `test_convert.py`, by hand |
| 7 Equation editor | Done, see Word equations above | `test_units.py`, `test_gui.py` |
| 8 Table editor, CSV and Excel import, width check | Done | `test_units.py`, `test_gui.py` |
| 9 Figures: PNG, JPEG, PDF, EPS, SVG; parts; resolution check | Done | `test_units.py`, `test_gui.py` |
| 10 Bibliography: DOI and Crossref, RIS, BibTeX, duplicates, unused and incomplete entries, styles | Done | `test_refs.py`, one live request to Crossref |
| 11 Journal check with the source of each rule, HTML report | Done | `test_units.py`, `test_cli.py` |
| 12 Assistant, off by default, proposals only | Done, see above | `test_ai.py` |
| 13 Build: engine choice, repeated runs, cache, stop, time limit, plain error messages | Done | `test_build.py`, `test_safety.py` |
| 14 Projects, snapshots, tracked changes, comments, submission ZIP | Done | `test_project.py`, `test_safety.py` |
| 15 Dockable panels, workspaces, distraction-free view, high-resolution screens | Done | By hand at 125 % scaling |
| 17 Program, online and offline installer, portable versions, file types, shortcuts, uninstall | Done | `scripts/test_installer.ps1` for both installers: installed, started, both samples built (offline version), removed, nothing left. Portable versions started and used from a folder with a space in its name. All on Windows 11, not on a freshly installed Windows and not on Windows 10 |
| 18 Wheel, source archive, publishing workflow | Done, not published | Installed in an empty environment |

## Conversions that were run

Both sample papers (IEEE journal and Elsevier) were converted to each of these,
compiled and compared:

IEEE Transactions, IEEE conference, elsarticle (numbered and author-year),
CAS single and double column, Springer LNCS, ACM, APS (REVTeX 4.2), Oxford
University Press, arXiv (article), and a class made up for the test that the
program had never seen. IEEE to Elsevier and back, and Elsevier to IEEE and
back, are tested as well.

All compile without errors and pass the content check. Remaining layout
messages: the CAS classes report their own title block as too wide (nothing is
cut off), and single lines in OUP and elsarticle are up to 29 pt too wide.

## Speed

Measured with `scripts/benchmark.py` on 25 December 2026 (Windows 11, 8 processor cores),
with a 55 KB document of 1878 lines, 42 tables and 42 figures:

| Step | Time |
|---|---|
| Open the project in the window | 0.5 s |
| Parse the whole document | 23 ms |
| Check labels, citations and files | 0.3 s |
| One key, source view (median, worst) | 3 ms, 6 ms |
| One key, visual view (median, worst) | 4 ms, 175 ms |
| Switch to the visual view | 0.6 s |
| First build | 7.2 s |
| Build when nothing changed | 48 ms |
| Convert to IEEE and check the content, without a build | 1.5 s |
