# Third-party software

LaTeX Journal Editor itself is under the MIT licence (see `LICENSE`). It uses the
components below. The Windows program has the full licence texts in the folder
`_internal/licenses`.

## Part of the Windows program

| Component | Used for | Licence |
|---|---|---|
| Python | Language runtime | PSF License 2.0 |
| Qt 6, PySide6, Shiboken6 | Interface | LGPL-3.0 (also GPL and commercial) |
| pypdfium2, PDFium and its libraries | PDF display and text search | BSD-3-Clause, Apache-2.0 and others |
| Pillow | Images | MIT-CMU |
| openpyxl, et_xmlfile | Excel import | MIT |
| keyring, jaraco.*, more-itertools, pywin32-ctypes | API keys in Windows Credential Manager | MIT, BSD-3-Clause |
| QtAwesome, QtPy | Icons | MIT |
| Material Design Icons (font inside QtAwesome) | Icons | Apache-2.0 / SIL OFL 1.1 |
| anthropic and its dependencies (httpx2, pydantic, anyio and others) | Optional assistant | MIT, BSD, Apache-2.0, MPL-2.0 |
| PyInstaller start program | Starts the `.exe` | GPL-2.0 with an exception that allows any licence for the packed program |

QtAwesome contains further icon fonts (Font Awesome, Phosphor, Remix, Codicons,
Elusive) that the program does not use. Their licences are SIL OFL 1.1, MIT,
Apache-2.0 and CC BY 4.0.

### Qt and the LGPL

Qt and PySide6 are used unchanged, as separate DLL files in
`_internal/PySide6`. You may replace them with your own build of the same
version. The source code is at <https://download.qt.io/official_releases/> and
<https://code.qt.io/cgit/pyside/pyside-setup.git/>. The texts of LGPL-3.0 and
GPL-3.0 are in `_internal/licenses`.

## TeX Live (offline installer, or downloaded at the first start)

The offline installer contains a selection of unchanged packages from TeX Live
2026. The online installer contains none of it: the program downloads TeX Live
from CTAN with the official `install-tl`.

* The overall conditions are in `texlive/current/LICENSE.TL` and `LICENSE.CTAN`.
* Most packages use the LaTeX Project Public License; others use GPL, OFL, MIT
  or BSD. The licence of each package is in
  `texlive/current/tlpkg/texlive.tlpdb` (field `catalogue-license`).
* The programs for Windows include Perl (Artistic/GPL) and Ghostscript
  (AGPL-3.0). They are separate programs that LaTeX Journal Editor starts; they are
  not linked into it.
* Source code: <https://tug.org/texlive/svn/> and <https://ctan.org/>. The
  documentation and source folders of packages are left out to save space.

## Journal templates

Publisher classes are not part of this repository. The library downloads
classes that their licence allows to be shared (IEEEtran, elsarticle, CAS,
acmart, llncs, REVTeX, OUP) from CTAN. For IEEE Access, Springer Nature,
Wiley, Taylor & Francis, MDPI and Cambridge the program opens the page of the
publisher, and the author imports the file.

The short start files in `resources/skeletons` were written for this project.
Publisher names are trademarks of their owners. This project is not connected
with any publisher.
