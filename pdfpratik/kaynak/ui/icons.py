"""Kurumsal duotone SVG ikonların temaya göre renklendirilip keskin çizilmesi."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from core.config import SVG_ICONS_DIR
from core.lang import rtl
from ui.theme import COLORS, theme

_SCALES = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)


@lru_cache(maxsize=None)
def _text(name: str) -> str:
    return (SVG_ICONS_DIR / f"{name}.svg").read_text(encoding="utf-8")


@lru_cache(maxsize=8192)  # küçük olursa simgeler her pencerede yeniden okunur ve program yavaşlar
def _pixmap(name: str, px: int, first: str, second: str) -> QPixmap:
    svg = _text(name)
    light = COLORS["light"]
    svg = svg.replace(light["brand"], "@1").replace(light["action"], "@2")
    svg = svg.replace("@1", first).replace("@2", second)
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter, QRectF(0, 0, px, px))
    painter.end()
    return pixmap


def pixmap(name: str, size: int, dpr: float = 1.0, mono: str | None = None) -> QPixmap:
    """`mono` verilirse ikon tek renk çizilir (renkli düğme üstü için)."""
    first = mono or theme.hex("brand")
    second = mono or theme.hex("action")
    result = QPixmap(_pixmap(name, round(size * dpr), first, second))
    result.setDevicePixelRatio(dpr)
    return result


def icon(name: str, size: int = 20, mono: str | None = None) -> QIcon:
    result = QIcon()
    first = mono or theme.hex("brand")
    second = mono or theme.hex("action")
    sub = theme.hex("sub")
    for scale in _SCALES:
        px = round(size * scale)
        result.addPixmap(_pixmap(name, px, first, second))
        result.addPixmap(_pixmap(name, px, sub, sub), QIcon.Mode.Disabled)
    return result


def before() -> str:
    """Önceki sayfa oku: sağdan sola yazılan dilde sağı gösterir."""
    return "chevron-right" if rtl() else "chevron-left"


def after() -> str:
    return "chevron-left" if rtl() else "chevron-right"


def qsize(size: int) -> QSize:
    return QSize(size, size)
