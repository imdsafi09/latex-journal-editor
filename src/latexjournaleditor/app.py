"""Start of the desktop application."""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from . import APP_NAME, __version__
    from .core import paths
    from .core.settings import Settings
    from .ui import theme

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ImadSafi.LaTeXJournalEditor")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    ico = paths.resources() / "icon.ico"
    if ico.is_file():
        app.setWindowIcon(QIcon(str(ico)))
    s = Settings()
    theme.apply(app, s.get("theme"))
    from .ui.window import Window

    w = Window(s)

    def hook(t, e, tb) -> None:
        """An error in one command must not close the program or lose text."""
        text = "".join(traceback.format_exception(t, e, tb))
        sys.stderr and sys.stderr.write(text)
        try:
            with open(paths.data_dir() / "errors.log", "a", encoding="utf-8") as f:
                f.write(f"--- {__version__}\n{text}\n")
            w._recover()
            w.say(f"Something went wrong: {e}. Your text is safe; a recovery copy was saved.", "error", [("Details", lambda: QMessageBox.information(w, "Details", text[-3000:]))])
        except Exception:
            pass

    sys.excepthook = hook
    w.show()
    for a in argv or []:
        if Path(a).exists():
            w.open_path(a)
    if "--setup-tex" in (argv or []) and not w.dist:  # chosen in the installer
        from PySide6.QtCore import QTimer

        QTimer.singleShot(400, w.install_tex)
    if os.environ.get("LJE_SMOKE"):  # used by the packaging test: start, draw one frame, stop
        from PySide6.QtCore import QTimer

        QTimer.singleShot(3000, app.quit)
    code = app.exec()
    from .ui import jobs

    if not jobs.stop_all(2000):  # a thread stuck in a network call would crash the shutdown of Qt
        os._exit(code)
    # Qt objects that Python frees after the QApplication crash the process, so the order is fixed here.
    sys.excepthook = sys.__excepthook__
    w = None
    shutdown(app)
    return code


def shutdown(app) -> None:
    import gc

    from PySide6.QtCore import QCoreApplication, QEvent

    from .ui import mathview

    c = app.clipboard()
    if (c.ownsClipboard() or app.platformName() == "offscreen") and (m := c.mimeData()) is not None and m.hasText():
        c.setText(m.text())  # copied text stays available, in an object that does not need Python
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
    mathview.font.cache_clear()
    mathview.metrics.cache_clear()
    app.shutdown()
