"""Makes the pictures in docs/images from the sample paper. No window appears on the screen.

    python scripts/make_screenshots.py <empty work folder, its path is visible in the pictures>
"""

import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
WORK = Path(sys.argv[1]).resolve()
OUT = ROOT / "docs/images"
if WORK.exists() and any(WORK.iterdir()):
    sys.exit(f"{WORK} is not empty")
os.environ |= {"LJE_HOME": str(WORK / "home"), "QT_SCALE_FACTOR": "1.2"}

from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QObject, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from latexjournaleditor.core.settings import Settings  # noqa: E402
from latexjournaleditor.ui import theme  # noqa: E402
from latexjournaleditor.ui.window import Window  # noqa: E402


class Hidden(QObject):
    """Windows are drawn, but do not appear. (The "offscreen" mode of Qt picks other fonts.)"""

    def eventFilter(self, o, e):
        if e.type() == QEvent.Type.Polish and o.isWidgetType() and o.isWindow():
            o.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        return False


def spin(until=lambda: False, sec=1.0):
    end = time.time() + sec
    while time.time() < end:
        QApplication.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return False


def wait(until, what):
    if not spin(until, 180):
        sys.exit(f"Took too long: {what}")
    spin(sec=1)


def shot(w, name):
    spin(sec=0.6)
    f = WORK / f"{name}.png"
    w.grab().save(str(f))
    im = Image.open(f).convert("RGB")
    k = 1.5 / w.devicePixelRatioF()
    return im.resize((round(im.width * k), round(im.height * k)), Image.Resampling.LANCZOS) if abs(k - 1) > 0.01 else im


def over(back, front):
    """A dialog in the middle of the window, which is dimmed."""
    im = Image.blend(back, Image.new("RGB", back.size, "#14323c"), 0.35)
    im.paste(front, ((back.width - front.width) // 2, (back.height - front.height) // 2))
    return im


def built(w):
    w.last = None
    w.build(True)
    wait(lambda: w.last is not None and not w.job.running, "build")
    if not w.last.pdf:
        sys.exit("The sample did not build")


app = QApplication([])
hidden = Hidden()
app.installEventFilter(hidden)
theme.apply(app, "light")
paper = WORK / "my-paper"
shutil.copytree(ROOT / "samples/ieee-journal", paper, ignore=shutil.ignore_patterns("_build", ".galley"))
w = Window(Settings(WORK / "home/settings.json"))
w.resize(1440, 900)
w.show()
w.open_project(paper)
spin(sec=1)
built(w)
frames = []
for m in ("source", "visual"):
    w.mode(m)
    t = w.tab()
    i = t.text().index("\\begin{abstract}")
    t.goto(i, i)
    im = shot(w, m)
    frames.append(im)

w.convert("elsarticle-num")
d = w.windows["convert"]
d.out.setText(str(WORK / "my-paper-elsevier"))
frames.append(over(im, shot(d, "convert-1")))
d._next()
wait(lambda: d.stack.currentIndex() == 1, "plan")
frames.append(over(im, shot(d, "convert-2")))
d._next()
wait(lambda: d.stack.currentIndex() == 3, "conversion")
if not d.result_.integrity.ok:
    sys.exit("The conversion lost something")
frames.append(over(im, shot(d, "convert-3")))
d._next()
wait(lambda: w.project.root.name == "my-paper-elsevier", "converted project")
built(w)
w.mode("source")
frames.append(shot(w, "converted"))

OUT.mkdir(parents=True, exist_ok=True)
frames[1].save(OUT / "editor.png", optimize=True)
small = [f.resize((1200, round(1200 * f.height / f.width)), Image.Resampling.LANCZOS).quantize(256, dither=Image.Dither.NONE) for f in frames]
small[0].save(OUT / "demo.gif", save_all=True, append_images=small[1:], duration=[2500, 3000, 2500, 3500, 3500, 3500], loop=0, optimize=True)
for f in OUT.iterdir():
    print(f"{f.stat().st_size / 1e3:7.0f} KB  {f.name}")
for n in range(w.tabs.count()):
    w.tabs.widget(n).buf.doc.setModified(False)
w.close()
