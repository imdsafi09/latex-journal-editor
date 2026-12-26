# PyInstaller: one folder with the desktop program and the command line program.
from pathlib import Path

ROOT = Path(SPECPATH).parent
RES = ROOT / "src/latexjournaleditor/resources"
STAGE = ROOT / "packaging/out/stage"  # clean copies made by scripts/build_release.py

datas = [
    (str(RES), "latexjournaleditor/resources"),
    (str(STAGE / "samples"), "latexjournaleditor/resources/samples"),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY.md"), "."),
    (str(STAGE / "licenses"), "licenses"),
]
hidden = ["keyring.backends.Windows", "win32timezone", "PySide6.QtSvg", "PySide6.QtNetwork", "PySide6.QtPrintSupport"]
# Qt modules and packages that the program does not use
no = ["tkinter", "pytest", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtDesigner", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtHelp",
      "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "numpy", "pandas", "matplotlib", "IPython", "setuptools", "pip"]


def analysis(script):
    return Analysis([str(ROOT / "packaging" / script)], pathex=[str(ROOT / "src")], datas=datas, hiddenimports=hidden, excludes=no, noarchive=False)


gui, cli = analysis("app_gui.py"), analysis("app_cli.py")
drop = ("opengl32sw.dll", "Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6VirtualKeyboard", "Qt6OpenGL", "qtvirtualkeyboard", "translations/qt")


def keep(toc):
    return [x for x in toc if not any(d.lower() in x[0].replace("\\", "/").lower() for d in drop)]


gui.binaries, cli.binaries, gui.datas, cli.datas = keep(gui.binaries), keep(cli.binaries), keep(gui.datas), keep(cli.datas)
VERSION = str(ROOT / "packaging/out/stage/version.txt")
e1 = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="LaTeXJournalEditor", console=False, icon=str(RES / "icon.ico"), version=VERSION, upx=False)
e2 = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="latex-journal-editor", console=True, icon=str(RES / "icon.ico"), version=VERSION, upx=False)
COLLECT(e1, gui.binaries, gui.datas, e2, cli.binaries, cli.datas, name="LaTeXJournalEditor", upx=False)
