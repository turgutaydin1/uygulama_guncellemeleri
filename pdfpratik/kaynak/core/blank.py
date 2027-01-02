"""Boş sayfa üretir: düz, çizgili veya kareli."""
from __future__ import annotations

import pymupdf

from core.backdrop import Backdrop, paint
from core.pdf_document import MUPDF_LOCK, Source
from core.lang import T_

SIZES = (("a4", T_("A4 (normal kâğıt)"), (595, 842)), ("a5", T_("A5 (yarım kâğıt)"), (420, 595)), ("a3", T_("A3 (büyük kâğıt)"), (842, 1191)))
STYLES = (("plain", T_("Düz")), ("lines", T_("Çizgili")), ("squares", T_("Kareli")))
NAME = T_("Boş sayfa.pdf")  # boş sayfalar bu adla tanınır
CM = 72 / 2.54
_INK = (0.72, 0.8, 0.86)


def make(size: tuple[float, float], count: int = 1, style: str = "plain", name: str = NAME,
         back: Backdrop | None = None) -> Source:
    w, h = size
    with MUPDF_LOCK:
        doc, known = pymupdf.open(), {}
        try:
            for _ in range(count):
                page = doc.new_page(width=w, height=h)
                if back:
                    paint(page, page.rect, size, 0, back, known)
                if style == "plain":
                    continue
                shape = page.new_shape()
                if style == "lines":
                    y = 2.2 * CM
                    while y < h - 1.4 * CM:
                        shape.draw_line((1.5 * CM, y), (w - 1.5 * CM, y))
                        y += 0.8 * CM
                else:
                    step = 0.5 * CM
                    across, down = int((w - 2 * CM) / step), int((h - 2 * CM) / step)
                    left, top = (w - across * step) / 2, (h - down * step) / 2
                    for i in range(across + 1):
                        shape.draw_line((left + i * step, top), (left + i * step, top + down * step))
                    for i in range(down + 1):
                        shape.draw_line((left, top + i * step), (left + across * step, top + i * step))
                shape.finish(color=_INK, width=0.5)
                shape.commit()
            return Source(doc.tobytes(deflate=True), name)
        finally:
            doc.close()
