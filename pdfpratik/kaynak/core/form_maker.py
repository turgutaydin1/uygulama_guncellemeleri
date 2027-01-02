"""Çizilmiş formu doldurulabilir yapar: boş tablo kutularını, noktalı ve düz çizgileri, onay kutucuklarını bulur.

Sayfanın görüntüsüne bakılır; böylece Word'den gelen form da taranmış form da aynı yolla bulunur.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Sequence

import pymupdf

from core.pdf_document import MUPDF_LOCK, PageRef, Source
from core.resize import opened
from core.lang import T_

K = 200 / 72  # görüntüdeki nokta / punto
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Spot:
    kind: str  # text, check
    box: Box   # punto, sayfa göründüğü gibi


def find(gray, words: Sequence[tuple] = ()) -> list[Spot]:
    """Sayfanın gri görüntüsündeki doldurulacak yerler. `words`: (x0, y0, x1, y1, yazı)."""
    import cv2
    import numpy

    height, width = gray.shape
    ink = cv2.adaptiveThreshold(gray, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 61, 14)
    across = cv2.morphologyEx(ink, cv2.MORPH_OPEN, numpy.ones((1, round(18 * K)), numpy.uint8))
    down = cv2.morphologyEx(ink, cv2.MORPH_OPEN, numpy.ones((round(11 * K), 1), numpy.uint8))
    grid = cv2.dilate(across | down, numpy.ones((3, 3), numpy.uint8))
    texts = [(pymupdf.Rect(w[:4]), w[4]) for w in words]
    found: list[Spot] = []

    def empty(x0, y0, x1, y1, inset=2.0) -> bool:
        a, b, c, d = (round(v) for v in (x0 + inset * K, y0 + inset * K, x1 - inset * K, y1 - inset * K))
        if c - a < 4 or d - b < 4:
            return False
        part = ink[b:d, a:c]
        return part.mean() < 0.004 and gray[b:d, a:c].mean() > 185

    # onay kutucukları: küçük, boş, dört köşesi de çizili kareler
    contours, tree = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for n, contour in enumerate(contours):
        child = tree[0][n][2]
        if tree[0][n][3] != -1 or child == -1:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if not (5 * K <= w <= 17 * K and 5 * K <= h <= 17 * K and abs(w - h) <= 0.16 * max(w, h)):
            continue
        hx, hy, hw, hh = cv2.boundingRect(contours[child])
        side = max(2, round(0.14 * w))
        corners = [ink[y:y + side, x:x + side], ink[y:y + side, x + w - side:x + w],
                   ink[y + h - side:y + h, x:x + side], ink[y + h - side:y + h, x + w - side:x + w]]
        if hw * hh > 0.4 * w * h and cv2.contourArea(contours[child]) > 0.8 * (hw - 1) * (hh - 1) \
                and all(c.mean() > 0.3 for c in corners) and ink[hy + 2:hy + hh - 2, hx + 2:hx + hw - 2].mean() < 0.06:
            found.append(Spot("check", (x / K, y / K, (x + w) / K, (y + h) / K)))

    # tablo kutuları: çizgilerle çevrili boşluklar
    count, _, stats, _ = cv2.connectedComponentsWithStats(1 - grid, connectivity=4)
    cells = []
    for x, y, w, h, area in stats[1:count]:
        if x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1:
            continue
        if w < 26 * K or not 9 * K <= h <= 220 * K or area < 0.9 * w * h or w > 0.97 * width:
            continue
        cells.append((x, y, x + w, y + h))
        if empty(x, y, x + w, y + h):
            found.append(Spot("text", (x / K, y / K, (x + w) / K, (y + h) / K)))
            continue
        # "Adı Soyadı:        " gibi, yazısı solda biten kutu
        inside = [(r, t) for r, t in texts if x / K <= (r.x0 + r.x1) / 2 <= (x + w) / K and y / K <= (r.y0 + r.y1) / 2 <= (y + h) / K]
        if inside:
            last = max(r.x1 for r, _ in inside)
            closing = max(inside, key=lambda i: i[0].x1)[1]
            one_row = max(r.y1 for r, _ in inside) - min(r.y0 for r, _ in inside) < 1.6 * max(r.height for r, _ in inside)
            if closing.endswith(":") and one_row and (x + w) / K - last > 50 and empty(last * K, y, x + w, y + h):
                found.append(Spot("text", (last + 3, y / K, (x + w) / K, (y + h) / K)))

    # "Adı: ........" ve "Adı: ______"
    for r, text in texts:
        run = re.search(r"[._…]{5,}\s*$|[…]{2,}\s*$", text)
        if run:
            start = r.x0 + r.width * run.start() / max(1, len(text))
            if r.x1 - start > 25:
                found.append(Spot("text", (start, r.y0 - 3, r.x1, r.y1)))

    # tek başına duran, üstü boş çizgi
    count, _, stats, _ = cv2.connectedComponentsWithStats(across, connectivity=8)
    for x, y, w, h, _ in stats[1:count]:
        top = y - round(13 * K)
        if not 45 * K <= w <= 0.62 * width or h > 2.5 * K or top < 0 or down[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4].any():
            continue
        if empty(x, top, x + w, y, 1.0):
            found.append(Spot("text", (x / K, top / K, (x + w) / K, y / K)))

    result: list[Spot] = []
    for s in found:  # üst üste gelenlerden ilki kalır
        box = pymupdf.Rect(s.box)
        if not any(abs(box & pymupdf.Rect(o.box)) > 0.3 * min(abs(box), abs(pymupdf.Rect(o.box))) for o in result):
            result.append(s)
    return _in_reading_order(result)


def _with_squares(spots: list[Spot], squares: list) -> list[Spot]:
    """Yazı olarak konmuş ☐ işaretlerinden görüntüde bulunamayanlar."""
    extra = []
    for r in squares:
        side, middle = min(r.width, r.height) * 0.8, (r.tl + r.br) / 2
        box = pymupdf.Rect(middle.x - side / 2, middle.y - side / 2, middle.x + side / 2, middle.y + side / 2)
        if side > 4 and not any(s.kind == "check" and abs(box & pymupdf.Rect(s.box)) > 0 for s in spots):
            extra.append(Spot("check", tuple(box)))
    return _in_reading_order(spots + extra) if extra else spots


def _in_reading_order(spots: list[Spot]) -> list[Spot]:
    rows: list[list[Spot]] = []
    for s in sorted(spots, key=lambda s: (s.box[1] + s.box[3]) / 2):
        middle = (s.box[1] + s.box[3]) / 2
        if rows and middle - (rows[-1][0].box[1] + rows[-1][0].box[3]) / 2 < 6:
            rows[-1].append(s)
        else:
            rows.append([s])
    return [s for row in rows for s in sorted(row, key=lambda s: s.box[0])]


def make(pages: Sequence[PageRef], base: Source,
         report: Callable[[int, int], None] = lambda n, total: None) -> tuple[bytes, int, int]:
    """Doldurulabilir kopya, yazı kutusu sayısı ve onay kutusu sayısı. Hiç yer bulunmazsa veri boştur."""
    import numpy

    counts = {"text": 0, "check": 0}
    with opened(pages, base) as (doc, encryption):
        for n in range(doc.page_count):
            report(n, doc.page_count)
            with MUPDF_LOCK:
                page = doc[n]
                pix = page.get_pixmap(matrix=pymupdf.Matrix(K, K), colorspace=pymupdf.csGRAY, alpha=False)
                gray = numpy.frombuffer(pix.samples, numpy.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()
                turn = page.rotation_matrix
                squares = [pymupdf.Rect(c["bbox"]) * turn for b in page.get_text("rawdict")["blocks"] for ln in b.get("lines", ())
                           for s in ln["spans"] for c in s["chars"] if c["c"] in "☐□▢❏❐❑❒◻⬜"]
                words = [(*(pymupdf.Rect(w[:4]) * turn), w[4]) for w in page.get_text("words")]
                del pix
            spots = _with_squares(find(gray, words), squares)
            with MUPDF_LOCK:
                for s in spots:
                    counts[s.kind] += 1
                    _add(doc, page, s, f"{T_("Yazı") if s.kind == 'text' else T_("Onay")} {counts[s.kind]}")
                del page
        if not any(counts.values()):
            return b"", 0, 0
        with MUPDF_LOCK:
            return doc.tobytes(garbage=2, deflate=True, encryption=encryption), counts["text"], counts["check"]


def _add(doc, page, spot: Spot, name: str) -> None:
    w = pymupdf.Widget()
    box = pymupdf.Rect(spot.box)
    w.field_name = name
    w.border_width = 0
    if spot.kind == "check":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_value = False
        w.rect = box * page.derotation_matrix
    else:
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.field_value = ""
        w.text_font, w.text_fontsize = "Helv", 0
        if box.height > 46:
            w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE
        w.rect = (box + (1.5, 1, -1.5, -1)) * page.derotation_matrix
    w.rect.normalize()
    added = page.add_widget(w)
    if page.rotation and added is not None:
        doc.xref_set_key(added.xref, "MK/R", str(page.rotation))
