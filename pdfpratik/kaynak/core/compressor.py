"""Sıkıştırma: 3 hazır profil ve aradaki her ayar için sürekli kaydırıcı.

Önce bakılan sayfanın sonucu ve boyut tahmini gelir, ardından bütün dosya arkada gerçekten sıkıştırılır.
"""
from __future__ import annotations

import time
from typing import Optional, Sequence

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from core.helper import run
from core.pdf_document import MUPDF_LOCK, PageRef, Source, pdf_bytes
from core.renderer import render
from core.shrink import Estimator, shrink
from core.lang import T_

# ad, kime, resim çözünürlüğü, JPEG kalitesi, kaydırıcıdaki yeri
PROFILES = (
    (T_("E-posta / Web"), T_("En küçük dosya"), 115, 60, 20),
    (T_("Dengeli"), T_("Önerilen"), 150, 75, 50),
    (T_("Yüksek Kalite"), T_("Baskıya uygun"), 235, 88, 80),
)
DEFAULT = 50
LOSSLESS = 100  # kaydırıcının sonu: resimlere hiç dokunulmaz
_STOPS = ((0, 72, 40), *((at, dpi, quality) for _, _, dpi, quality, at in PROFILES), (99, 300, 95))


def settings_at(position: int) -> tuple[Optional[int], int]:
    """Kaydırıcı yeri (0-100) -> (DPI, JPEG kalitesi). DPI None ise resimler aynen kalır."""
    if position >= LOSSLESS:
        return None, 0
    for (x0, d0, q0), (x1, d1, q1) in zip(_STOPS, _STOPS[1:]):
        if position <= x1:
            k = (position - x0) / (x1 - x0)
            return round(d0 + (d1 - d0) * k), round(q0 + (q1 - q0) * k)
    return 300, 95


def compress(data: bytes, password: Optional[str], protected: bool, position: int, stopped=lambda: False,
             progress=None) -> tuple[bytes, dict]:
    """(sıkıştırılmış dosya, {changed: küçültülen resim sayısı, contents: yeri ne tutuyor})"""
    dpi, quality = settings_at(position)
    answer, out = run({"op": "compress", "dpi": dpi, "quality": quality, "protected": protected},
                      data, password or "", stopped, progress)
    return out, answer


class CompressThread(QThread):
    """Kaydırıcı oynarsa süren hesap bırakılıp istenene geçilir."""
    prepared = Signal(object)            # sıkıştırılmamış hali
    estimated = Signal(int, int)         # yer, tahmini bayt
    done = Signal(int, object, object)   # yer, baytlar, compress sonucundaki bilgiler
    progress = Signal(int, int)          # yer, yüzde
    drawn = Signal(object, int, object)  # yer (None: asıl hali), sayfa, QImage
    failed = Signal(str)

    def __init__(self, pages: Sequence[PageRef], base: Source, first: int, page: int, scale: float, parent=None):
        super().__init__(parent)
        self.pages, self.base, self.wanted, self.page, self.scale = pages, base, first, page, scale
        self.results: set[int] = set()  # penceredeki sonuçlar; pencere eskileri atınca buradan da siler
        self._shown: set = set()
        self._guessed: set[int] = set()
        self._password: Optional[str] = None
        self._data = b""
        self._single: Optional[tuple[int, bytes]] = None  # bakılan sayfa, tek sayfalık belge olarak
        self._estimator: Optional[Estimator] = None

    def _quick(self) -> bool:
        """Kısa işlerden bir tanesini yapar: sayfa görüntüsü, boyut tahmini. Yapacak iş yoksa False."""
        page, wanted = self.page, self.wanted
        for at in (None, wanted):
            if (at, page) in self._shown:
                continue
            self._shown.add((at, page))
            if self._single is None or self._single[0] != page:
                self._single = page, self._one_page(page)
            data = self._single[1]
            if at is not None:
                with MUPDF_LOCK:
                    data, _ = shrink(data, "", *settings_at(at), False, trim=False)
            self.drawn.emit(at, page, self._image(data))
            return True
        for at in (wanted, *(p[4] for p in PROFILES)):
            if at in self._guessed:
                continue
            self._guessed.add(at)
            if self._estimator is None:
                with MUPDF_LOCK:
                    self._estimator = Estimator(self._data, self._password or "")
            self.estimated.emit(at, min(len(self._data), self._estimator.size(*settings_at(at))))
            return True
        return False

    def _one_page(self, page: int) -> bytes:
        import pymupdf

        with MUPDF_LOCK:
            doc, one = pymupdf.open(stream=self._data, filetype="pdf"), pymupdf.open()
            try:
                if self._password:
                    doc.authenticate(self._password)
                one.insert_pdf(doc, from_page=page, to_page=page)
                return one.tobytes()
            finally:
                one.close()
                doc.close()

    def _image(self, data: bytes) -> QImage:
        source = Source(data, "")
        wide, high = source.sizes[0]
        return render(source, 0, max(1, round(wide * min(self.scale, 4000 / max(wide, high)))))

    def run(self) -> None:
        try:
            self._data = data = pdf_bytes(self.pages, self.base)
            protected = self.base.protected and any(p.source is self.base for p in self.pages)
            self._password = self.base.password if protected else None
            self.prepared.emit(data)
            while not self.isInterruptionRequested():
                if self._quick():
                    continue
                at = self.wanted
                if at in self.results:
                    time.sleep(0.04)
                    continue

                def stopped() -> bool:
                    self._quick()  # dosya hesaplanırken çevrilen sayfa bekletilmez
                    return self.isInterruptionRequested() or self.wanted != at
                try:
                    result, facts = compress(data, self._password, protected, at, stopped,
                                             lambda n, k=at: self.progress.emit(k, n))
                except InterruptedError:
                    continue
                self.results.add(at)
                self.done.emit(at, *((result, facts) if len(result) < len(data) else (data, {**facts, "changed": 0})))
        except Exception as exc:
            self.failed.emit(str(exc))
