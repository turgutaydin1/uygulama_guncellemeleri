"""Görünmez Türkçe OCR: tanınan kelimeler, taranmış resmin üstüne görünmez yazı olarak konur."""
from __future__ import annotations

from typing import Sequence

import pymupdf
from PySide6.QtCore import QPointF

from core.backdrop import marked
from core.config import ASSETS_DIR
from core.editor_engine import Mapper, OcrEdit
from core.helper import HelperError, run
from core.pdf_document import MUPDF_LOCK, PageRef, PdfError
from core.lang import T_

TESSDATA = ASSETS_DIR / "tessdata"
DPI = 300


def is_scanned(ref: PageRef) -> bool:
    """Yazısı olmayan ama resmi olan sayfa."""
    with MUPDF_LOCK:
        view, index = ref.view
        page = view.doc[index]
        result = not page.get_text("text").strip() and any(not marked(view.doc, i[0]) for i in page.get_images())
        del page
    return result


def looks_scanned(pages: Sequence[PageRef], sample: int = 6) -> bool:
    step = max(1, len(pages) // sample)
    chosen = pages[::step][:sample]
    return sum(map(is_scanned, chosen)) * 2 > len(chosen)


def recognize(ref: PageRef, stopped=lambda: False) -> OcrEdit | None:
    from core import scan_text
    page = scan_text.read(ref, stopped)
    if not page.words:
        return None
    corner = Mapper(ref, 1).to_page(QPointF(0, 0))
    return OcrEdit(corner.x(), corner.y(), ref.rotation, tuple((w.x0, w.base, w.x1 - w.x0, w.text) for w in page.words))


def raw_words(ref: PageRef, stopped=lambda: False) -> tuple[list, bytes]:
    """Tanınan kelimeler (sol, taban, genişlik, yazı, üst, satır) ve sayfanın 300 dpi görüntüsü (PPM).

    Yatay yerler güvenilirdir; dikey yerler satırın çevresindeki logo ve çizgilerle kayabilir (core/scan_text.py düzeltir).
    """
    if not (TESSDATA / "tur.traineddata").exists():
        raise PdfError(T_("Türkçe metin tanıma dosyası (assets/tessdata/tur.traineddata) bulunamadı."))
    with MUPDF_LOCK:
        view, index = ref.view
        page = view.doc[index]
        matrix = pymupdf.Matrix(DPI / 72, DPI / 72).prerotate(ref.rotation)
        picture = page.get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB).tobytes("ppm")
        del page
    try:
        answer, _ = run({"op": "ocr", "dpi": DPI, "tessdata": str(TESSDATA)}, picture, stopped=stopped)
    except HelperError as exc:
        raise PdfError(T_("Metin tanınamadı: {0}").format(exc)) from exc
    kx, ky = ref.size[0] / answer["size"][0], ref.size[1] / answer["size"][1]
    return [(x * kx, y * ky, w * kx, text, top * ky, n) for x, y, w, text, top, n in answer["words"]], picture
