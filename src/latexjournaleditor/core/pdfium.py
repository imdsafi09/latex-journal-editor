"""PDFium is not thread-safe; every use goes through this lock."""

import threading

LOCK = threading.RLock()


def page_texts(data: bytes) -> list[str]:
    import pypdfium2 as pdfium

    with LOCK:
        d = pdfium.PdfDocument(data)
        try:
            out = []
            for i in range(len(d)):
                tp = d[i].get_textpage()
                out.append(tp.get_text_bounded())
                tp.close()
            return out
        finally:
            d.close()
