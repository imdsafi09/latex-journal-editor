"""Writes docs/demo: both sample papers before and after a conversion, with the reports. Needs LaTeX."""

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import pypdfium2 as pdfium  # noqa: E402
from PIL import Image  # noqa: E402

from latexjournaleditor.convert.engine import Converter  # noqa: E402
from latexjournaleditor.templates.library import Library  # noqa: E402
from latexjournaleditor.texenv.detect import detect  # noqa: E402


def first_pages(pdf: Path, n: int = 2, h: int = 760) -> Image.Image:
    d = pdfium.PdfDocument(pdf)
    ims = [d[i].render(scale=h / d[i].get_height()).to_pil().convert("RGB") for i in range(min(n, len(d)))]
    s = Image.new("RGB", (sum(i.width for i in ims) + 12 * (len(ims) + 1), h + 24), "#c7cfd7")
    x = 12
    for i in ims:
        s.paste(i, (x, 12))
        x += i.width + 12
    d.close()
    return s


def main() -> None:
    out = ROOT / "docs/demo"
    dist = detect()
    for name, src, target in (("ieee-to-elsevier", "ieee-journal", "elsarticle-num"), ("elsevier-to-ieee", "elsevier-article", "ieee-trans")):
        with tempfile.TemporaryDirectory() as t:
            m = Path(t) / src
            shutil.copytree(ROOT / "samples" / src, m)
            folder, sample = Library().directory(target)
            c = Converter(m, folder, sample=Path(sample) if sample else None, dist=dist)
            c.analyse()
            r = c.convert(Path(t) / name)
            d = out / name
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True)
            for f in ("conversion-report.html", "conversion-report.md"):
                shutil.copy2(r.out / f, d)
            shutil.copy2(r.main, d / "converted.tex")
            first_pages(r.original_build.pdf).save(d / "before.png", optimize=True)
            first_pages(r.build.pdf).save(d / "after.png", optimize=True)
            shutil.copy2(r.build.pdf, d / "converted.pdf")
            c.cleanup()
            print(name, "build", r.build.ok, "content", r.integrity.ok, "original unchanged", r.source_intact)


main()
