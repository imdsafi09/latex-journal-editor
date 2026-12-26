"""Draws the program icon and the document icon. Usage: python scripts/make_icon.py"""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPolygonF  # noqa: E402

OUT = Path(__file__).parents[1] / "src/latexjournaleditor/resources"
INK, CYAN, MAGENTA, PAPER = "#12303C", "#1693B5", "#D22B74", "#FFFFFF"


def sheet(p: QPainter, x: float, y: float, w: float, h: float, fold: float) -> None:
    page = QPolygonF([QPointF(x, y), QPointF(x + w - fold, y), QPointF(x + w, y + fold), QPointF(x + w, y + h), QPointF(x, y + h)])
    p.setBrush(QColor(PAPER))
    p.drawPolygon(page)
    p.setBrush(QColor("#BFD6DE"))
    p.drawPolygon(QPolygonF([QPointF(x + w - fold, y), QPointF(x + w, y + fold), QPointF(x + w - fold, y + fold)]))


def draw(n: int, doc: bool) -> QImage:
    i = QImage(n * 4, n * 4, QImage.Format.Format_ARGB32)
    i.fill(Qt.GlobalColor.transparent)
    p = QPainter(i)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(n * 4 / 64, n * 4 / 64)
    p.setPen(Qt.PenStyle.NoPen)
    if doc:
        p.setBrush(QColor(INK))
        p.drawRect(QRectF(9, 3, 46, 58))
        sheet(p, 11, 5, 42, 54, 12)
        x, y, w = 17, 14, 30
    else:
        bg = QPainterPath()
        bg.addRoundedRect(QRectF(2, 2, 60, 60), 13, 13)
        p.fillPath(bg, QColor(INK))
        sheet(p, 14, 9, 36, 46, 10)
        x, y, w = 19, 17, 26
    small = n < 28
    # a title and two columns: the page of a journal
    p.setBrush(QColor(MAGENTA))
    p.drawRect(QRectF(x, y, w * 0.62, 5 if small else 4))
    p.setBrush(QColor(CYAN))
    c = (w - 4) / 2
    rows = 3 if small else 5
    step = (28 if not doc else 36) / rows
    for r in range(rows):
        for k in (0, 1):
            last = r == rows - 1 and k == 1
            p.drawRect(QRectF(x + k * (c + 4), y + 9 + r * step, c * (0.55 if last else 1), 4.4 if small else 3))
    p.end()
    return i.scaled(n, n, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def save(name: str, doc: bool) -> None:
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    pics = []
    for n in sizes:
        q = draw(n, doc).convertToFormat(QImage.Format.Format_RGBA8888)
        pics.append(Image.frombuffer("RGBA", (n, n), bytes(q.constBits()), "raw", "RGBA", q.bytesPerLine(), 1).copy())
    pics[-1].save(OUT / f"{name}.ico", sizes=[(n, n) for n in sizes], append_images=pics[:-1])
    pics[-1].save(OUT / f"{name}.png")


app = QGuiApplication([])
save("icon", False)
save("document", True)
print(*sorted(p.name for p in OUT.glob("*.ico")))
