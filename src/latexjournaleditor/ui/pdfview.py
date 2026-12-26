"""PDF preview. Pages are rendered with PDFium in a background thread."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

import pypdfium2 as pdfium
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.pdfium import LOCK
from . import jobs, theme

GAP = 14


def render_page(data_or_doc, i: int, scale: float) -> QImage:
    """Call with LOCK held."""
    page = data_or_doc[i]
    try:
        b = page.render(scale=scale, rev_byteorder=False)
        img = QImage(b.buffer, b.width, b.height, b.stride, {4: QImage.Format.Format_RGB32, 3: QImage.Format.Format_BGR888, 1: QImage.Format.Format_Grayscale8}[b.n_channels]).copy()
        b.close()
        return img
    finally:
        page.close()


class PdfView(QAbstractScrollArea):
    clicked = Signal(int, float, float)  # page (0-based), x and y in points from the top left; with Ctrl or a double click
    page_changed = Signal(int, int)
    scaled = Signal(float)

    def __init__(self):
        super().__init__()
        self.doc = None
        self.path: Path | None = None
        self.sizes: list[tuple[float, float]] = []
        self.scale, self.fit = 1.0, "width"  # pixels per point; width, page or ""
        self.cache: OrderedDict[tuple[int, int], QImage] = OrderedDict()
        self.old: dict[int, QImage] = {}  # shown until the new page is ready
        self.wait: set[tuple[int, int]] = set()
        self.gen = 0
        self.flash: tuple[int, list[QRectF]] | None = None
        self.hits: list[tuple[int, QRectF]] = []
        self.hit = -1
        self.sel: tuple[int, QPointF, QPointF] | None = None
        self._sel_text, self._sel_boxes = "", []
        self._pan: QPoint | None = None
        self.message = "Build the project to see the PDF here"
        self.setObjectName("pdf")
        self.setFrameShape(self.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("PDF preview")
        self.viewport().setMouseTracking(True)
        self._off = QTimer(self, singleShot=True, interval=1600)
        self._off.timeout.connect(lambda: (setattr(self, "flash", None), self.viewport().update()))
        self.verticalScrollBar().valueChanged.connect(lambda _: self.page_changed.emit(self.page() + 1, len(self.sizes)))
        self.verticalScrollBar().setSingleStep(40)

    # -- document --
    def load(self, path: Path | None) -> bool:
        """Show a file, keeping the place when it is a new build of the same document."""
        keep = (self.verticalScrollBar().value(), self.horizontalScrollBar().value()) if path and self.path == path else None
        try:
            data = path.read_bytes() if path else None
            with LOCK:
                new = pdfium.PdfDocument(data) if data else None
                sizes = [new.get_page_size(i) for i in range(len(new))] if new else []
        except (OSError, pdfium.PdfiumError):
            return False
        with LOCK:
            if self.doc:
                self.doc.close()
            self.doc = new
        self.gen += 1
        self.old = {i: img for (i, _), img in self.cache.items()} if keep else {}
        self.cache.clear()
        self.wait.clear()
        self.sizes, self.path = sizes, path
        self.hits, self.hit, self.sel, self.flash = [], -1, None, None
        self._sel_text, self._sel_boxes = "", []
        self._fit()
        if keep:
            self.verticalScrollBar().setValue(keep[0])
            self.horizontalScrollBar().setValue(keep[1])
        else:
            self.verticalScrollBar().setValue(0)
        self.page_changed.emit(self.page() + 1, len(sizes))
        self.viewport().update()
        return True

    # -- geometry --
    def _tops(self) -> list[float]:
        y, out = GAP, []
        for _, h in self.sizes:
            out.append(y)
            y += h * self.scale + GAP
        out.append(y)
        return out

    def _fit(self) -> None:
        if self.sizes and self.fit:
            w, h = max(s[0] for s in self.sizes), max(s[1] for s in self.sizes)
            vw, vh = self.viewport().width() - 2 * GAP, self.viewport().height() - 2 * GAP
            self.scale = max(0.1, vw / w if self.fit == "width" else min(vw / w, vh / h))
            self.scaled.emit(self.scale)
        self._bars()

    def _bars(self) -> None:
        w = max((s[0] for s in self.sizes), default=0) * self.scale + 2 * GAP
        vp = self.viewport()
        self.verticalScrollBar().setRange(0, max(0, int(self._tops()[-1] - vp.height())))
        self.verticalScrollBar().setPageStep(vp.height())
        self.horizontalScrollBar().setRange(0, max(0, int(w - vp.width())))
        self.horizontalScrollBar().setPageStep(vp.width())

    def set_scale(self, s: float, at: QPointF | None = None) -> None:
        self.fit = ""
        s = max(0.15, min(8.0, s))
        at = at or QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        hit = self._at(at)
        self.scale = s
        self._bars()
        if hit:
            i, x, y = hit
            self.verticalScrollBar().setValue(int(self._tops()[i] + y * s - at.y()))
            self.horizontalScrollBar().setValue(int(self._left(i, 0) + x * s - at.x()))
        self.scaled.emit(s)
        self.viewport().update()

    def set_fit(self, how: str) -> None:
        p = self.page()
        self.fit = how
        self._fit()
        self.go_page(p)
        self.viewport().update()

    def resizeEvent(self, e) -> None:
        f = self.verticalScrollBar().value() / max(1.0, self._tops()[-1])
        self._fit()
        if self.fit:
            self.verticalScrollBar().setValue(int(f * self._tops()[-1]))

    def _left(self, i: int, sx: int | None = None) -> float:
        w = self.sizes[i][0] * self.scale
        sx = self.horizontalScrollBar().value() if sx is None else sx
        return max(GAP, (self.viewport().width() - w) / 2) - sx

    def page(self) -> int:
        y = self.verticalScrollBar().value() + self.viewport().height() * 0.35
        t = self._tops()
        return max(0, next((i for i in range(len(self.sizes)) if y < t[i + 1]), len(self.sizes) - 1))

    def go_page(self, i: int) -> None:
        if self.sizes:
            self.verticalScrollBar().setValue(int(self._tops()[max(0, min(i, len(self.sizes) - 1))] - GAP / 2))

    def _at(self, q: QPointF) -> tuple[int, float, float] | None:
        y = q.y() + self.verticalScrollBar().value()
        t = self._tops()
        for i in range(len(self.sizes)):
            if t[i] - GAP / 2 <= y < t[i + 1] - GAP / 2:
                return i, (q.x() - self._left(i)) / self.scale, (y - t[i]) / self.scale
        return None

    def show_boxes(self, page: int, boxes: list[QRectF]) -> None:
        """Flash a place, for the jump from the source."""
        if not boxes or page >= len(self.sizes):
            return
        self.flash = (page, boxes)
        y = self._tops()[page] + boxes[0].top() * self.scale
        sb = self.verticalScrollBar()
        if not sb.value() + 60 < y < sb.value() + self.viewport().height() - 80:
            sb.setValue(int(y - self.viewport().height() * 0.35))
        self._off.start()
        self.viewport().update()

    # -- painting --
    def paintEvent(self, _) -> None:
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), theme.color("paper"))
        if not self.sizes:
            p.setPen(theme.color("dim"))
            p.drawText(self.viewport().rect().adjusted(20, 0, -20, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        dpr = self.devicePixelRatioF()
        k = int(self.scale * dpr * 1000)
        sy, t, vh = self.verticalScrollBar().value(), self._tops(), self.viewport().height()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        need = []
        for i, (w, h) in enumerate(self.sizes):
            y = t[i] - sy
            if y > vh + 400 or t[i + 1] - sy < -400:
                continue
            r = QRectF(self._left(i), y, w * self.scale, h * self.scale)
            img = self.cache.get((i, k))
            if img is None:
                need.append(i)
                img = next((v for (j, _), v in reversed(self.cache.items()) if j == i), self.old.get(i))
            p.fillRect(r.adjusted(-1, -1, 1, 1), theme.color("line"))
            p.fillRect(r, Qt.GlobalColor.white)
            if img is not None:
                p.drawImage(r, img)

            def box(q: QRectF, r=r) -> QRectF:
                return QRectF(r.x() + q.x() * self.scale, r.y() + q.y() * self.scale, q.width() * self.scale, q.height() * self.scale)

            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            for n, (j, q) in enumerate(self.hits):
                if j == i:
                    p.fillRect(box(q), Qt.GlobalColor.yellow if n != self.hit else theme.QColor("#FFB74D"))
            if self.sel and self.sel[0] == i:
                for q in self._sel_boxes:
                    p.fillRect(box(q), theme.QColor("#A8D8EA"))
            if self.flash and self.flash[0] == i:
                for q in self.flash[1]:
                    p.fillRect(box(q).adjusted(-3, -2, 3, 2), theme.QColor("#A5E3F5"))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        for i in need:
            self._request(i, k)

    def _request(self, i: int, k: int) -> None:
        key = (i, k)
        if key in self.wait or len(self.wait) > 6:
            return
        self.wait.add(key)
        gen, doc = self.gen, self.doc

        def work(_):
            with LOCK:
                return render_page(doc, i, k / 1000) if self.gen == gen else None

        def done(img) -> None:
            self.wait.discard(key)
            if img is not None and gen == self.gen:
                self.cache[key] = img
                self.old.pop(i, None)
                while len(self.cache) > 24:
                    self.cache.popitem(last=False)
            self.viewport().update()

        jobs.start(work, done, lambda *_: self.wait.discard(key))

    # -- input --
    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_scale(self.scale * (1.12 if e.angleDelta().y() > 0 else 1 / 1.12), e.position())
            return
        super().wheelEvent(e)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        self.viewport().update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.MiddleButton:
            self._pan = e.position().toPoint()
        elif e.button() == Qt.MouseButton.LeftButton and (h := self._at(e.position())):
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.clicked.emit(*h)
                return
            self.sel = (h[0], QPointF(h[1], h[2]), QPointF(h[1], h[2]))
            self._sel_text, self._sel_boxes = "", []
            self.viewport().update()

    def mouseDoubleClickEvent(self, e) -> None:
        if h := self._at(e.position()):
            self.sel = None
            self.clicked.emit(*h)

    def mouseMoveEvent(self, e) -> None:
        if self._pan is not None:
            d = e.position().toPoint() - self._pan
            self._pan = e.position().toPoint()
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
        elif e.buttons() & Qt.MouseButton.LeftButton and self.sel and (h := self._at(e.position())) and h[0] == self.sel[0]:
            self.sel = (self.sel[0], self.sel[1], QPointF(h[1], h[2]))
            self._select()

    def mouseReleaseEvent(self, e) -> None:
        self._pan = None

    def _select(self) -> None:
        i, a, b = self.sel
        h = self.sizes[i][1]
        with LOCK:
            page = self.doc[i]
            tp = page.get_textpage()
            try:
                x = tp.get_index(a.x(), h - a.y(), 12, 12)
                y = tp.get_index(b.x(), h - b.y(), 12, 12)
                if x is None or y is None:
                    return
                x, y = sorted((x, y))
                self._sel_text = tp.get_text_range(x, y - x + 1)
                out = []
                for k in range(tp.count_rects(x, y - x + 1)):
                    l, bo, r, to = tp.get_rect(k)
                    out.append(QRectF(l, h - to, r - l, to - bo))
                self._sel_boxes = out
            finally:
                tp.close()
                page.close()
        self.viewport().update()

    def selected_text(self) -> str:
        return self._sel_text

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        if e.matches(QKeySequence.StandardKey.Copy):
            if self._sel_text:
                QApplication.clipboard().setText(self._sel_text)
        elif e.key() == K.Key_Home:
            self.go_page(0)
        elif e.key() == K.Key_End:
            self.go_page(len(self.sizes) - 1)
        else:
            super().keyPressEvent(e)

    # -- search --
    def search(self, s: str) -> int:
        self.hits, self.hit = [], -1
        if self.doc and s.strip():
            with LOCK:
                for i in range(len(self.sizes)):
                    page = self.doc[i]
                    tp = page.get_textpage()
                    f = tp.search(s)
                    while (m := f.get_next()) and len(self.hits) < 2000:
                        for k in range(tp.count_rects(*m)):
                            l, b, r, t = tp.get_rect(k)
                            self.hits.append((i, QRectF(l, self.sizes[i][1] - t, r - l, t - b)))
                    tp.close()
                    page.close()
        self.viewport().update()
        return len(self.hits)

    def next_hit(self, d: int = 1) -> None:
        if self.hits:
            self.hit = (self.hit + d) % len(self.hits)
            i, q = self.hits[self.hit]
            self.verticalScrollBar().setValue(int(self._tops()[i] + q.top() * self.scale - self.viewport().height() * 0.35))
            self.viewport().update()


class PdfPanel(QWidget):
    """The view with its tool line."""

    def __init__(self):
        super().__init__()
        self.view = PdfView()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        h = QHBoxLayout()
        h.setContentsMargins(6, 3, 6, 3)
        h.setSpacing(2)
        v.addLayout(h)
        v.addWidget(self.view, 1)

        def btn(tip: str, icon: str, fn) -> QToolButton:
            b = QToolButton()
            b.setIcon(theme.icon(icon))
            b.setProperty("gicon", icon)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda: fn())
            h.addWidget(b)
            return b

        btn("Previous page", "mdi6.chevron-up", lambda: self.view.go_page(self.view.page() - 1))
        self.num = QLineEdit()
        self.num.setFixedWidth(42)
        self.num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.num.setAccessibleName("Page number")
        self.num.returnPressed.connect(lambda: self.num.text().isdigit() and self.view.go_page(int(self.num.text()) - 1))
        h.addWidget(self.num)
        self.of = QLabel("of 0")
        h.addWidget(self.of)
        btn("Next page", "mdi6.chevron-down", lambda: self.view.go_page(self.view.page() + 1))
        h.addSpacing(8)
        btn("Zoom out", "mdi6.magnify-minus-outline", lambda: self.view.set_scale(self.view.scale / 1.2))
        self.zoom = QComboBox()
        self.zoom.setAccessibleName("Zoom")
        self.zoom.addItems(["Fit width", "Fit page", "50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "300 %"])
        self.zoom.setEditable(True)
        self.zoom.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.zoom.setFixedWidth(92)
        self.zoom.activated.connect(lambda _: self._zoom())
        self.zoom.lineEdit().returnPressed.connect(self._zoom)
        h.addWidget(self.zoom)
        btn("Zoom in", "mdi6.magnify-plus-outline", lambda: self.view.set_scale(self.view.scale * 1.2))
        h.addStretch(1)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find in PDF")
        self.find.setMaximumWidth(170)
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._find)
        self.find.returnPressed.connect(lambda: self.view.next_hit())
        h.addWidget(self.find)
        self.view.page_changed.connect(self._page)
        self.view.scaled.connect(self._scaled)

    def _page(self, i: int, n: int) -> None:
        if not self.num.hasFocus():
            self.num.setText(str(i if n else 0))
        self.of.setText(f"of {n}")

    def _scaled(self, s: float) -> None:
        self.zoom.setEditText({"width": "Fit width", "page": "Fit page"}.get(self.view.fit, f"{s * 72 / self.logicalDpiX() * 100:.0f} %"))

    def _zoom(self) -> None:
        t = self.zoom.currentText()
        if t.startswith("Fit"):
            self.view.set_fit("width" if "width" in t else "page")
        else:
            try:
                self.view.set_scale(float(t.strip(" %")) / 100 * self.logicalDpiX() / 72)
            except ValueError:
                pass

    def _find(self, s: str) -> None:
        n = self.view.search(s) if len(s) > 1 else self.view.search("")
        self.find.setToolTip(f"{n} found")
        self.view.next_hit()
