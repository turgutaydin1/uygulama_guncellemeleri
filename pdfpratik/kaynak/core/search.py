"""Belge içi arama (arka planda, Türkçe I/ı ve İ/i duyarlı)."""
from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QRectF, QThread, Signal

from core.pdf_document import MUPDF_LOCK, PageRef


def tr_lower(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


def tr_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def find_on_page(ref: PageRef, needle: str) -> list[QRectF]:
    """Eşleşmeleri, sayfanın ek dönüş uygulanmamış görünümündeki koordinatlarla verir."""
    hits: list[QRectF] = []
    with MUPDF_LOCK:
        view, index = ref.view
        page = view.doc[index]
        text_page = page.get_textpage()
        for variant in dict.fromkeys((needle, tr_lower(needle), tr_upper(needle))):
            for rect in page.search_for(variant, textpage=text_page):
                r = rect * page.rotation_matrix
                r.normalize()
                q = QRectF(r.x0, r.y0, r.width, r.height)
                if not any(_same(q, h) for h in hits):
                    hits.append(q)
        del text_page, page
    hits.sort(key=lambda r: (round(r.top()), r.left()))
    return hits


def _same(a: QRectF, b: QRectF) -> bool:
    i = a.intersected(b)
    smaller = min(a.width() * a.height(), b.width() * b.height())
    return smaller > 0 and i.width() * i.height() > 0.6 * smaller


class SearchThread(QThread):
    found = Signal(int, object)  # sayfa uid, [QRectF]

    def __init__(self, pages: Sequence[PageRef], needle: str, parent=None):
        super().__init__(parent)
        self.pages, self.needle = pages, needle

    def run(self) -> None:
        for ref in self.pages:
            if self.isInterruptionRequested():
                return
            try:
                hits = find_on_page(ref, self.needle)
            except Exception:
                continue
            if hits:
                self.found.emit(ref.uid, hits)
