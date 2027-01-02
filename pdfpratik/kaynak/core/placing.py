"""Damga, imza, resim veya yazıyı bir ya da birçok sayfada aynı yere koyma."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF

from core import editor_engine as ee
from core.backdrop import cover, upright
from core.pdf_document import PageRef
from core.lang import T_

SPOTS = ((T_("Sağ alt"), 1.0, 1.0), (T_("Alt orta"), 0.5, 1.0), (T_("Sol alt"), 0.0, 1.0), (T_("Tam orta"), 0.5, 0.5), (T_("Sağ orta"), 1.0, 0.5),
         (T_("Sol orta"), 0.0, 0.5), (T_("Sağ üst"), 1.0, 0.0), (T_("Üst orta"), 0.5, 0.0), (T_("Sol üst"), 0.0, 0.0))
SIZES = ((T_("Küçük"), 0.2), (T_("Orta"), 0.3), (T_("Büyük"), 0.45))
MARGIN = 28.0


def rect_at(size: tuple[float, float], shape: float, spot: tuple[float, float], share: float) -> QRectF:
    """Resmin sayfadaki yeri (ekran puntosu). `shape`: yükseklik / genişlik."""
    w, h = size
    width = min(w, h * 0.75) * share
    height = width * shape
    if height > h * 0.4:
        width, height = width * h * 0.4 / height, h * 0.4
    margin = min(MARGIN, w * 0.06, h * 0.06)
    return QRectF(margin + (w - 2 * margin - width) * spot[0], margin + (h - 2 * margin - height) * spot[1], width, height)


def image_at(ref: PageRef, data: bytes, shape: float, spot: tuple[float, float], share: float) -> ee.ImageEdit:
    box = rect_at(ref.size, shape, spot, share)
    at = ee.Mapper(ref, 1).to_page(box.topLeft())
    return ee.ImageEdit(at.x(), at.y(), box.width(), box.height(), data, ref.rotation)


def behind(edit: ee.ImageEdit, source: PageRef, target: PageRef, strength: int | None = None) -> ee.ImageEdit:
    """Resmi `target` sayfasının arka planı yapar: oranı bozulmadan sayfayı kaplar."""
    w, h = target.size
    strength = edit.strength if strength is None else strength
    origin = upright(edit.origin or edit.data, (source.rotation - edit.angle) % 360)
    at = ee.Mapper(target, 1).to_page(QPointF(0, 0))
    return ee.ImageEdit(at.x(), at.y(), w, h, cover(origin, round(w), round(h), strength), target.rotation, True, origin, strength)


def with_backdrop(ref: PageRef, back: ee.ImageEdit, drop: int | None = None) -> tuple:
    """Sayfanın düzenlemeleri, yeni arka planla. Bir sayfada tek arka plan olur; `drop` yerinden kalkan resmin sırasıdır."""
    return (*(e for n, e in enumerate(ref.edits) if n != drop and not getattr(e, "behind", False)), back)


def same_place(edit, source: PageRef, target: PageRef):
    """Nesnenin kopyası, öteki sayfada kenarlara göre aynı yerde. Sayfa boyu farklıysa oranı korunur."""
    box = ee.Mapper(source, 1).to_screen(ee.bounds(edit))

    def along(start: float, length: float, old: float, new: float) -> float:
        free = old - length
        return start / free * (new - length) if free > 1 else start
    corner = QPointF(along(box.x(), box.width(), source.size[0], target.size[0]),
                     along(box.y(), box.height(), source.size[1], target.size[1]))
    # ImageEdit ve TextEdit'in (x, y)'si nesnenin ekrandaki sol üst köşesidir
    at = ee.Mapper(target, 1).to_page(corner)
    return replace(edit, x=at.x(), y=at.y(), angle=(edit.angle - source.rotation + target.rotation) % 360)
