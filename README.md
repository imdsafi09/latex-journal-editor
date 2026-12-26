# LaTeX Journal Editor

A free LaTeX editor for Windows with a ribbon like Word's, a visual mode, and a
converter that moves a paper from one journal template to another, for example
from IEEE to Elsevier, Springer LNCS or ACM.

![The visual mode of LaTeX Journal Editor next to the PDF](https://raw.githubusercontent.com/imdsafi09/latex-journal-editor/main/docs/images/editor.png)

* **Convert between journals.** Give it your manuscript and the template of the
  new journal. It shows a plan, writes a new project, compiles it, and then
  checks that no word, number, equation, citation, label or image was lost. The
  original is never changed.
* **Write your way.** LaTeX source, a visual view, or both next to the PDF.
  Formatting in the visual view changes only the LaTeX it touches.
* **LaTeX is included.** The program sets up its own TeX Live and adds missing
  packages after asking. An existing TeX Live or MiKTeX works too.
* **Private.** Nothing about your manuscript leaves the computer unless you ask
  for it.

This is version 0.1.0. [docs/STATUS.md](docs/STATUS.md) says what was tested and what is
missing.

## Install

**Windows 10 or 11 (64-bit).** Get one of these four files from the
[Releases page](https://github.com/imdsafi09/latex-journal-editor/releases/latest); no administrator rights and no Python needed:

| File | For whom |
|---|---|
| `LaTeXJournalEditor-0.1.0-setup.exe` | Most people. LaTeX is downloaded at the first start (about 300 MB) |
| `LaTeXJournalEditor-0.1.0-offline-setup.exe` | Computers without internet. LaTeX is inside |
| `LaTeXJournalEditor-0.1.0-portable.zip` | Unpack and start. Settings stay in the folder |
| `LaTeXJournalEditor-0.1.0-offline-portable.zip` | The same, with LaTeX inside |

The files are not signed, so Windows SmartScreen can show a warning.

**With Python 3.12 or newer**, from the wheel:

```
pip install latex_journal_editor-0.1.0-py3-none-any.whl
latex-journal-editor
```

Add `[ai]` for the optional assistant. If no LaTeX is found, the program offers
to install one; `latex-journal-editor install-tex` does the same.

## Convert a manuscript

![From an IEEE paper to an Elsevier paper: source, visual mode, plan, result](https://raw.githubusercontent.com/imdsafi09/latex-journal-editor/main/docs/images/demo.gif)

In the program: **Journal Templates > Convert manuscript**. On the command line:

```
latex-journal-editor convert my-paper elsarticle-num -o my-paper-elsevier
latex-journal-editor convert my-paper journal-template.zip --plan
```

A complete example with its report is in [docs/demo](docs/demo/README.md).

## Documentation

* [User guide](docs/USER_GUIDE.md)
* [Developer guide](docs/DEVELOPER.md) and [architecture](docs/ARCHITECTURE.md)
* [Status and known limits](docs/STATUS.md)
* [Third-party software](THIRD_PARTY.md)

MIT licence. Not connected with the LaTeX Project or any publisher.
