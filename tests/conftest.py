import os
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Without real fonts, the offscreen platform of Qt corrupts memory when it lays out superscript small capitals
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"))
os.environ["LJE_HOME"] = tempfile.mkdtemp(prefix="lje-test-")
os.environ["LJE_NO_SYSTEM_TEX"] = "1"  # never touch the user's own TeX installation
if (ROOT / "runtime/texlive").is_dir():
    os.environ.setdefault("LJE_TEXLIVE", str(ROOT / "runtime/texlive"))


@pytest.fixture(scope="session")
def dist():
    from latexjournaleditor.texenv import detect

    d = detect.detect()
    if d is None:
        pytest.skip("no TeX distribution")
    return d


@pytest.fixture(scope="session")
def samples():
    return ROOT / "samples"


@pytest.fixture(scope="session", autouse=True)
def _orderly_exit():
    """Ends Qt in the same order as the program does."""
    yield
    from PySide6.QtWidgets import QApplication

    if a := QApplication.instance():
        from latexjournaleditor.app import shutdown

        shutdown(a)
