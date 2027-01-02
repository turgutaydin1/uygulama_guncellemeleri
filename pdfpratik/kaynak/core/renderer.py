"""Arka plan sayfa çizimi + bellek sınırlı önbellek."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Optional

import pymupdf
from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtGui import QImage, QTransform

from core.pdf_document import MUPDF_LOCK, PageRef, Source

CACHE_BYTES = 384 * 1024 * 1024
MAX_PIXELS = 32_000_000
STRIP_SECONDS = 0.08

Key = tuple[int, int, int]  # kaynak, sayfa, piksel genişliği


def clamp_width(ref: PageRef, width: int) -> int:
    w, h = ref.base_size
    limit = int((MAX_PIXELS * w / max(h, 1)) ** 0.5)
    return max(16, min(width, limit))


def _whole(source: Source, index: int, matrix) -> QImage:
    with MUPDF_LOCK:
        pix = source.doc[index].get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB)
        return QImage(pix.samples_mv, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()


def render(source: Source, index: int, width: int) -> QImage:
    """Sayfayı şeritler halinde çizer. MuPDF çizerken Python'u kilitler; ağır sayfada arayüz arada nefes alır."""
    with MUPDF_LOCK:
        page = source.doc[index]
        scale = width / max(page.rect.width, 1)
        matrix = pymupdf.Matrix(scale, scale)
        area = (page.rect * matrix).irect
        shapes = page.get_displaylist()
        del page
    image = QImage(area.width, area.height, QImage.Format.Format_RGB888)
    out, stride = memoryview(image.bits()), image.bytesPerLine()
    y, rows = 0, 64
    while y < area.height:
        started = time.perf_counter()
        end = min(area.height, y + rows)
        clip = pymupdf.Rect(0, (y + 0.01) / scale, area.width / scale, (end - 0.01) / scale)
        with MUPDF_LOCK:
            pix = shapes.get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB, clip=clip)
            if (pix.y, pix.width, pix.height) != (y, area.width, end - y):
                del out  # yuvarlama beklenenden farklı: tek parça çiz
                return _whole(source, index, matrix)
            if pix.stride == stride:
                out[y * stride:end * stride] = pix.samples_mv
            else:
                for k in range(pix.height):
                    at = (y + k) * stride
                    out[at:at + pix.stride] = pix.samples_mv[k * pix.stride:(k + 1) * pix.stride]
            del pix
        spent = time.perf_counter() - started
        y = end
        rows = max(16, min(2000, int(rows * min(8.0, STRIP_SECONDS / max(spent, 0.0005)))))
        time.sleep(0.004)  # sırayı arayüze ver; 0 yetmez, öbür çizim araya girer
    del out
    return image


def page_image(ref: PageRef, width: float, gray: bool) -> QImage:
    """Sayfanın ekranda durduğu yönde, `width` piksel genişliğinde görüntüsü."""
    base = width if ref.rotation % 180 == 0 else width * ref.base_size[0] / ref.base_size[1]
    image = render(*ref.view, clamp_width(ref, max(1, round(base))))
    if ref.rotation:
        image = image.transformed(QTransform().rotate(ref.rotation))
    return image.convertToFormat(QImage.Format.Format_Grayscale8) if gray else image


class _Worker(QThread):
    done = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cond = threading.Condition()
        self._queues: OrderedDict[int, list] = OrderedDict()
        self._stop = False

    def submit(self, owner: int, jobs: list) -> None:
        with self._cond:
            self._queues.pop(owner, None)
            if jobs:
                self._queues[owner] = jobs
                self._queues.move_to_end(owner, last=False)
            self._cond.notify()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify()
        self.wait()

    def run(self) -> None:
        while True:
            with self._cond:
                while not self._queues and not self._stop:
                    self._cond.wait()
                if self._stop:
                    return
                owner = next(iter(self._queues))
                key, ref = self._queues[owner].pop(0)
                if not self._queues[owner]:
                    del self._queues[owner]
            try:
                image = render(*ref.view, key[2])
            except Exception:
                image = QImage()  # bozuk sayfa: boş çizilir, tekrar denenmez
            del ref
            self.done.emit(key, image)


class RenderService(QObject):
    """Görünen sayfaları çizer. Her görünüm yalnızca o an istediği işleri bekletir."""

    ready = Signal(int, int)  # kaynak kimliği, sayfa

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cache: OrderedDict[Key, QImage] = OrderedDict()
        self._widths: dict[tuple[int, int], set[int]] = {}
        self._bytes = 0
        self._worker = _Worker(self)
        self._worker.done.connect(self._store)
        self._worker.start()

    def get(self, ref: PageRef, width: int) -> Optional[QImage]:
        key = (*ref.face, width)
        image = self._cache.get(key)
        if image is not None:
            self._cache.move_to_end(key)
        return image

    def current(self, ref: PageRef, width: int) -> Optional[QImage]:
        """Sayfanın son halinin, başka boyutta da olsa hazır görüntüsü."""
        return self._closest(ref.face, width)

    def nearest(self, ref: PageRef, width: int) -> Optional[QImage]:
        """Tam çözünürlük hazır olana kadar gösterilecek en yakın kopya."""
        return self._closest(ref.face, width) or (ref.before and self._closest(ref.before, width)) or None

    def _closest(self, page: tuple[int, int], width: int) -> Optional[QImage]:
        widths = [w for w in self._widths.get(page, ()) if not self._cache[(*page, w)].isNull()]
        if not widths:
            return None
        larger = [w for w in widths if w >= width]
        return self._cache[(*page, min(larger) if larger else max(widths))]

    def request(self, owner: int, wanted: list[tuple[PageRef, int]]) -> None:
        jobs, seen = [], set()
        for ref, width in wanted:
            key = (*ref.face, width)
            if key not in self._cache and key not in seen:
                seen.add(key)
                jobs.append((key, ref))
        self._worker.submit(owner, jobs)

    def _store(self, key: Key, image: QImage) -> None:
        if key in self._cache:
            return
        self._cache[key] = image
        self._widths.setdefault(key[:2], set()).add(key[2])
        self._bytes += image.sizeInBytes()
        while self._bytes > CACHE_BYTES and len(self._cache) > 1:
            self._drop(next(iter(self._cache)))
        self.ready.emit(key[0], key[1])

    def _drop(self, key: Key) -> None:
        self._bytes -= self._cache.pop(key).sizeInBytes()
        widths = self._widths[key[:2]]
        widths.discard(key[2])
        if not widths:
            del self._widths[key[:2]]

    def forget(self, live_sources: set[int]) -> None:
        for key in [k for k in self._cache if k[0] not in live_sources]:
            self._drop(key)

    def shutdown(self) -> None:
        self._worker.stop()
