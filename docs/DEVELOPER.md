# Developer guide

Read [ARCHITECTURE.md](ARCHITECTURE.md) first. The one rule: the LaTeX text is
the only document, and every change is a list of `Edit(start, end, text)`.

## Set up

```
python -m venv .venv
.venv\Scripts\pip install -e ".[dev,ai]"
.venv\Scripts\python scripts\provision_runtime.py runtime\texlive compact
set LJE_TEXLIVE=%CD%\runtime\texlive
.venv\Scripts\latex-journal-editor
```

| Variable | Effect |
|---|---|
| `LJE_HOME` | Folder for settings and downloads. Use one for tests |
| `LJE_TEXLIVE` | Private TeX Live to use |
| `LJE_NO_SYSTEM_TEX=1` | Ignore TeX Live and MiKTeX of the computer. **Set this for tests**: MiKTeX installs packages by itself when a build needs them |
| `LJE_SMOKE=1` | Start, draw the window, stop after three seconds |

## Tests

```
set QT_QPA_PLATFORM=offscreen
set QT_QPA_FONTDIR=C:\Windows\Fonts
pytest
```

Without `QT_QPA_FONTDIR` the offscreen platform of Qt has no fonts and can crash. Tests that
need TeX skip themselves when there is none.

| File | What it covers |
|---|---|
| `test_parser.py` | Byte-exact round trips, damaged input, edits |
| `test_format.py` | Ribbon commands as edits |
| `test_convert.py` | Conversions with real publisher classes, an unseen class, there and back, damage that the content check must notice |
| `test_build.py` | Engines, bibliography, SyncTeX, error messages |
| `test_safety.py` | Archives, trust, shell escape, file access, limits, cancel |
| `test_gui.py` | Every command in all three views, random typing in the visual view compared with the source |
| `test_project.py`, `test_units.py`, `test_cli.py`, `test_ai.py`, `test_update.py` | The rest |

`python scripts/benchmark.py` times what a user waits for. `python scripts/check_compact.py`
checks which packages the compact TeX Live covers.

## Add a journal

1. **Only the library entry:** add an `Entry` to `templates/catalog.py`. The
   template analysis works from the class and its sample.
2. **A front matter format of its own:** add a reader in `convert/manuscript.py`, a writer in
   `convert/writers.py` and the test for the dialect in
   `convert/template.py`.
3. **An environment that must change:** add a rule to `convert/transforms.py`. Each rule
   reports what it did.
4. Add the pair to `test_conversion` in `tests/test_convert.py`.

The content check (`convert/integrity.py`) must not import the reader, the
writers or the rules. If the converter leaves text out on purpose, use
`Reader.drop`, so that the report names it.

## Add a command

Add it to `ui/bars.py`. The ribbon, menus, shortcuts and the command palette
read the same table, and `test_gui.py` runs it in all views. Do work that takes longer than
a moment with `ui/jobs.py`.

## TeX Live, things that cost time

* `tlmgr` splits `--repository` at spaces, and user names contain spaces. See
  `repo_arg` in `texenv/packages.py`.
* `tlmgr` refuses updates **and installations** as soon as the server has a newer
  `tlmgr`, so an offline installer that is a day old is affected. `_update_tlmgr`
  runs first. It can also report success
  after a failure. The package manager compares revisions afterwards.
* CTAN mirrors lag behind each other by days. `newest_first` in
  `texenv/provision.py` uses only servers with the newest state.
* `texmf.cnf` and `fonts.conf` contain absolute paths. `settle` in
  `texenv/detect.py` corrects them after a move.

## Build a release

Needs [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```
python scripts/build_release.py --tex runtime/texlive
```

This writes the installers, portable ZIPs, wheel, source archive and
`SHA256SUMS.txt` to `packaging/out/release`, and starts the finished program
once without Python or TeX on the path. Without `--tex` only the online
versions are made. `--only app,installer` builds parts.

To publish: raise `__version__` in `src/latexjournaleditor/__init__.py`, commit, build,
test the installers, and make a GitHub release with a tag such as `v0.1.0`
and all files from `packaging/out/release`. For PyPI, start
`.github/workflows/release.yml` by hand on that tag. It uses Trusted Publishing,
which has to be set up on PyPI once.

`scripts/make_screenshots.py <empty folder>` renews the pictures in the README.

The updater in the program reads the newest GitHub release (`updates.feed` in
the settings), and installs a file only if its checksum is in that list.

The programs are not code-signed. For a wide release, sign
`LaTeXJournalEditor.exe`, `latex-journal-editor.exe` and the installers.
