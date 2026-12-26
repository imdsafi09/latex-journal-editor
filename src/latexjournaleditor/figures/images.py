"""Image facts and conversions. The source image is never changed."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

VECTOR = {".pdf", ".eps", ".svg", ".ps"}


@dataclass
class ImageInfo:
    path: Path
    kind: str  # vector | raster | unknown
    width: float = 0  # pixels, or points for vector images
    height: float = 0
    dpi: float = 0  # as stored in the file, 0 = none
    mode: str = ""
    error: str = ""


def info(p: Path) -> ImageInfo:
    ext = p.suffix.lower()
    try:
        if ext == ".pdf":
            import pypdfium2 as pdfium

            from ..core.pdfium import LOCK

            with LOCK:
                d = pdfium.PdfDocument(p.read_bytes())
                try:
                    w, h = d[0].get_size()
                    raster = _pdf_is_raster(d[0])
                finally:
                    d.close()
            return ImageInfo(p, "raster in PDF" if raster else "vector", w, h)
        if ext in (".eps", ".ps"):
            head = p.read_bytes()[:20000].decode("latin-1")
            m = re.search(r"%%(?:HiRes)?BoundingBox:\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", head)
            return ImageInfo(p, "vector", float(m[3]) - float(m[1]), float(m[4]) - float(m[2])) if m else ImageInfo(p, "vector", error="The EPS file has no bounding box")
        if ext == ".svg":
            t = p.read_text("utf-8", "replace")[:5000]
            m = re.search(r'viewBox\s*=\s*["\']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', t)
            return ImageInfo(p, "vector", float(m[1]), float(m[2])) if m else ImageInfo(p, "vector")
        from PIL import Image

        with Image.open(p) as im:
            d = im.info.get("dpi", (0, 0))
            return ImageInfo(p, "raster", im.width, im.height, float(d[0] or 0), im.mode)
    except Exception as e:  # a broken image must not stop a check
        return ImageInfo(p, "unknown", error=f"{type(e).__name__}: {e}")


def _pdf_is_raster(page) -> bool:
    kinds = [o.type for o in page.get_objects(max_depth=3)]
    return bool(kinds) and all(k == 3 for k in kinds)


def effective_dpi(i: ImageInfo, width_pt: float) -> float:
    """Resolution at the printed width."""
    return i.width / (width_pt / 72.0) if i.kind == "raster" and width_pt > 0 else 0


# Text and column widths in points, for resolution checks before the first build
WIDTHS = {"IEEEtran": (516, 252), "elsarticle": (390, 390), "cas-sc": (468, 468), "cas-dc": (522, 255), "acmart": (396, 396), "llncs": (347, 347), "revtex4-2": (510, 246), "article": (345, 345)}


def printed_width(options: str, cls: str, star: bool) -> float:
    """Width in points of \\includegraphics[...]; 0 if it cannot be told."""
    text, col = WIDTHS.get(cls, (0, 0))
    if m := re.search(r"width\s*=\s*([\d.]*)\s*\\(textwidth|linewidth|columnwidth|hsize)", options):
        base = text if m[2] == "textwidth" or star else col
        return float(m[1] or 1) * base
    if m := re.search(r"width\s*=\s*([\d.]+)\s*(cm|mm|in|pt)", options):
        return float(m[1]) * {"cm": 28.35, "mm": 2.835, "in": 72, "pt": 1}[m[2]]
    return 0


def svg_to_pdf(src: Path, dest: Path) -> None:
    """Vector conversion through Qt."""
    from PySide6.QtCore import QMarginsF, QRectF, QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter
    from PySide6.QtSvg import QSvgRenderer

    r = QSvgRenderer(str(src))
    if not r.isValid():
        raise ValueError(f"{src.name} is not a valid SVG file")
    s = r.viewBoxF().size() if not r.viewBoxF().isEmpty() else QSizeF(r.defaultSize())
    w = QPdfWriter(str(dest))
    w.setResolution(1200)
    w.setPageSize(QPageSize(QSizeF(s.width() * 0.75, s.height() * 0.75), QPageSize.Unit.Point, "", QPageSize.SizeMatchPolicy.ExactMatch))
    w.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Point)
    p = QPainter(w)
    r.render(p, QRectF(0, 0, w.width(), w.height()))
    p.end()


_thumbs: dict[tuple, object] = {}


def thumbnail(p: Path, width: int):
    """A QImage preview about ``width`` pixels wide, or None when the format cannot be shown."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QImage, QImageReader

    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime_ns, st.st_size, width)
    if key in _thumbs:
        return _thumbs[key]
    img = None
    ext = p.suffix.lower()
    if ext == ".pdf":
        import pypdfium2 as pdfium

        from ..core.pdfium import LOCK
        from ..ui.pdfview import render_page

        try:
            with LOCK:
                d = pdfium.PdfDocument(p.read_bytes())
                try:
                    img = render_page(d, 0, width / max(1.0, d.get_page_size(0)[0]))
                finally:
                    d.close()
        except (OSError, pdfium.PdfiumError):
            img = None
    elif ext not in (".eps", ".ps"):
        r = QImageReader(str(p))
        r.setAutoTransform(True)
        size = r.size()
        if size.isValid() and size.width() * size.height() > 0:
            if size.width() > width or ext == ".svg":
                r.setScaledSize(QSize(width, max(1, round(size.height() * width / size.width()))))
        got = r.read()
        img = None if got.isNull() else got.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        _ = Qt
    if len(_thumbs) > 200:
        _thumbs.clear()
    _thumbs[key] = img
    return img
