"""Seçilen bir alanı veya simgeyi (logo, kaşe, sosyal medya simgesi…) bütün sayfalarda bulup kapatır."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Sequence

import numpy
import pymupdf
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from core.editor_engine import Mapper, RedactEdit, color_patch
from core.pdf_document import MUPDF_LOCK, PageRef, Source, _assemble
from core.redactor import BLACK, WHITE, Outcome, _looks

Box = tuple[float, float, float, float]  # sayfanın ekranda durduğu halinde, punto
SCALES = (1.0, 0.9, 1.1, 0.8, 1.25, 0.67, 1.5)
ENOUGH, SURE = 0.64, 0.78  # benzerlik eşiği; aradakiler listede işaretsiz gelir, kararı kullanıcı verir


class PlainArea(Exception):
    """Seçilen alanda benzeri aranabilecek bir şekil yok."""


@dataclass(frozen=True)
class Spot:
    page: int
    box: Box
    sure: bool = True


def plain_copy(pages: Sequence[PageRef], base: Source) -> Source:
    """Düzenlemeleri, dönüşleri ve kırpmaları işlenmiş, şifresiz çalışma kopyası."""
    from core.security import drop_hidden_layers

    with MUPDF_LOCK:
        doc = _assemble(pages, base)
        try:
            drop_hidden_layers(doc)
            data = doc.tobytes(garbage=2, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)
        finally:
            doc.close()
    return Source(data, base.name)


def shown_box(ref: PageRef, box: QRectF) -> Box:
    return Mapper(ref, 1).to_screen(box).normalized().getCoords()


def same_place(source: Source, page: int, box: Box) -> list[Spot]:
    """Her sayfada aynı yer. Sayfa boyları farklıysa alan yakın olduğu kenara göre yerleştirilir."""
    w, h = source.sizes[page]
    x0, y0, x1, y1 = box
    right, low = w - x1 < x0, h - y1 < y0
    spots = []
    for n, (pw, ph) in enumerate(source.sizes):
        dx, dy = pw - w if right else 0, ph - h if low else 0
        r = pymupdf.Rect(x0 + dx, y0 + dy, x1 + dx, y1 + dy) & pymupdf.Rect(0, 0, pw, ph)
        if not r.is_empty and min(r.width, r.height) > 1:
            spots.append(Spot(n, tuple(r)))
    return spots


def _shot(source: Source, page: int, zoom: float) -> numpy.ndarray:
    with MUPDF_LOCK:
        pix = source.doc[page].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False, colorspace=pymupdf.csGRAY)
        return numpy.frombuffer(pix.samples, numpy.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()


def _edges(image: numpy.ndarray) -> numpy.ndarray:
    import cv2
    smooth = cv2.GaussianBlur(image, (3, 3), 0)
    return cv2.magnitude(cv2.Sobel(smooth, cv2.CV_32F, 1, 0), cv2.Sobel(smooth, cv2.CV_32F, 0, 1))


def _trimmed(image: numpy.ndarray) -> tuple[int, int, int, int]:
    """Seçimin kenarındaki boş zemini atar: (sol, üst, sağ, alt)."""
    rim = numpy.concatenate([image[0], image[-1], image[:, 0], image[:, -1]])
    ink = numpy.abs(image.astype(int) - int(numpy.median(rim))) > 28
    if ink.sum() < 12:
        raise PlainArea
    ys, xs = numpy.where(ink.any(1))[0], numpy.where(ink.any(0))[0]
    return max(0, xs[0] - 1), max(0, ys[0] - 1), min(image.shape[1], xs[-1] + 2), min(image.shape[0], ys[-1] + 2)


def look_alikes(source: Source, page: int, box: Box,
                report: Callable[[int, int], None] = lambda done, total: None) -> list[Spot]:
    """Seçilen görüntünün benzerleri, bütün sayfalarda ve biraz büyük/küçük hallerinde."""
    import cv2

    small = min(box[2] - box[0], box[3] - box[1])
    zoom = max(1.0, min(3.0, 36 / max(small, 1)))
    first = _shot(source, page, zoom)
    x0, y0, x1, y1 = (max(0, round(v * zoom)) for v in box)
    model = first[y0:y1, x0:x1]
    if min(model.shape, default=0) < 6:
        raise PlainArea
    left, top, right, bottom = _trimmed(model)
    model = model[top:bottom, left:right]
    if min(model.shape) < 6 or model.std() < 6:
        raise PlainArea
    spots = []
    for n in range(len(source.sizes)):
        report(n, len(source.sizes))
        image = _shot(source, n, zoom)
        lines = _edges(image)
        found = []  # (puan, x, y, w, h)
        for scale in SCALES:
            shape = max(6, round(model.shape[1] * scale)), max(6, round(model.shape[0] * scale))
            if shape[0] > image.shape[1] or shape[1] > image.shape[0]:
                continue
            part = model if scale == 1 else cv2.resize(model, shape, interpolation=cv2.INTER_AREA)
            sharp = _edges(part)
            tone = numpy.abs(cv2.matchTemplate(image, part, cv2.TM_CCOEFF_NORMED))
            line = cv2.matchTemplate(lines, sharp, cv2.TM_CCOEFF_NORMED)
            # Zemin rengi değişse veya renkler tersine dönse de çizgiler aynıdır.
            score = numpy.nan_to_num(numpy.maximum(tone * 0.5 + line * 0.5, line - 0.03), posinf=0, neginf=0)
            # Düz alanda benzerlik ölçüsü anlamsız sayılar verir: orada gerçekten çizgi olmalı.
            size = shape[0] * shape[1]
            total = cv2.integral(lines)
            energy = (total[shape[1]:, shape[0]:] - total[:-shape[1], shape[0]:] - total[shape[1]:, :-shape[0]]
                      + total[:-shape[1], :-shape[0]]) / size
            score[energy < 0.3 * float(sharp.mean())] = 0
            peak = cv2.dilate(score, numpy.ones((5, 5)))
            for y, x in zip(*numpy.where((score >= ENOUGH) & (score == peak))):
                found.append((float(score[y, x]), int(x), int(y), *shape))
        kept: list[tuple] = []
        for hit in sorted(found, reverse=True):
            _, x, y, w, h = hit
            if all(max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b)) < 0.3 * min(w * h, c * d)
                   for _, a, b, c, d in kept):
                kept.append(hit)
            if len(kept) >= 200:
                break
        pw, ph = source.sizes[n]
        for score, x, y, w, h in sorted(kept, key=lambda k: (k[2], k[1])):
            spots.append(Spot(n, (max(0, (x - 1) / zoom), max(0, (y - 1) / zoom),
                                  min(pw, (x + w + 1) / zoom), min(ph, (y + h + 1) / zoom)), score >= SURE))
    if not any(s.page == page and pymupdf.Rect(s.box).intersects(pymupdf.Rect(box)) for s in spots):
        spots.append(Spot(page, box))
    return sorted(spots, key=lambda s: (s.page, s.box[1], s.box[0]))


def thumbnail(source: Source, spot: Spot, width: int, height: int) -> QImage:
    """Bulunan yerin, çevresiyle birlikte küçük resmi; alan turuncu çerçeveli."""
    x0, y0, x1, y1 = spot.box
    wide, high = x1 - x0, y1 - y0
    k = min(width / (wide * 1.8), height / (high * 1.8))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    clip = pymupdf.Rect(cx - width / k / 2, cy - height / k / 2, cx + width / k / 2, cy + height / k / 2)
    result = QImage(width, height, QImage.Format.Format_RGB888)
    result.fill(0xEFECE6)
    from PySide6.QtGui import QColor, QPainter, QPen
    with MUPDF_LOCK:
        page = source.doc[spot.page]
        seen = clip & page.rect
        pix = page.get_pixmap(clip=seen, matrix=pymupdf.Matrix(k, k), alpha=False, colorspace=pymupdf.csRGB)
        image = QImage(pix.samples_mv, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        del pix, page
    p = QPainter(result)
    p.drawImage(round((seen.x0 - clip.x0) * k), round((seen.y0 - clip.y0) * k), image)
    p.setPen(QPen(QColor("#EA580C"), 2))
    p.drawRect(QRectF((x0 - clip.x0) * k, (y0 - clip.y0) * k, wide * k, high * k))
    p.end()
    return result


def close_areas(source: Source, spots: Sequence[Spot], black: bool) -> Outcome:
    """Alanların içindeki yazıyı, resmi ve bağlantıyı siler; yerini siyahla veya sayfa rengiyle örter."""
    by_page: dict[int, list[Box]] = {}
    for spot in spots:
        by_page.setdefault(spot.page, []).append(spot.box)
    refs = source.refs()
    for n, boxes in by_page.items():
        patches = () if black else tuple(color_patch(refs[n], box) for box in boxes)
        refs[n] = replace(refs[n], edits=(RedactEdit(tuple(boxes), BLACK if black else WHITE, patches, tuple(boxes)),),
                          look=next(_looks))
    with MUPDF_LOCK:
        doc = _assemble(refs, source)
        try:
            for n, boxes in by_page.items():
                page = doc[n]
                for link in page.get_links():
                    place = link["from"] * page.rotation_matrix
                    place.normalize()
                    middle = (place.tl + place.br) / 2
                    if any(pymupdf.Rect(box).contains(middle) for box in boxes):
                        page.delete_link(link)
            for xref in range(1, doc.xref_length()):  # kapatılmamış halini taşıyan küçük resim ve özel veriler
                for key in ("Thumb", "PieceInfo"):
                    if doc.xref_get_key(xref, key)[0] != "null":
                        doc.xref_set_key(xref, key, "null")
            data = doc.tobytes(garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)
        finally:
            doc.close()
    return Outcome(data, {}, sorted(by_page))
