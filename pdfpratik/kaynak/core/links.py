"""PDF'in içindeki bağlantılar: belge içi sayfaya gidenler ve internet adresleri."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pymupdf
from PySide6.QtCore import QRectF

from core.pdf_document import MUPDF_LOCK, PageRef
from core.lang import T_

_known: dict[tuple[int, int], tuple] = {}
SAFE = ("http://", "https://", "mailto:")


@dataclass(frozen=True)
class Link:
    box: tuple[float, float, float, float]  # sayfanın döndürülmüş hali, sol üstten
    page: Optional[int] = None              # kaynak belgedeki sayfa
    url: str = ""

    @property
    def title(self) -> str:
        return self.url or T_("Sayfaya git")


def on_page(ref: PageRef) -> tuple[Link, ...]:
    key = ref.source.id, ref.index
    if key not in _known:
        if len(_known) > 200:
            _known.clear()
        _known[key] = _read(ref.source, ref.index)
    return _known[key]


def _read(source, index: int) -> tuple[Link, ...]:
    found = []
    try:
        with MUPDF_LOCK:
            page = source.doc[index]
            for item in page.get_links():
                box = pymupdf.Rect(item["from"])
                box.normalize()
                box = tuple(box)
                uri = (item.get("uri") or "").strip()
                if uri.lower().startswith(SAFE):
                    found.append(Link(box, url=uri))
                elif item["kind"] in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED) and int(item.get("page", -1)) >= 0:
                    found.append(Link(box, page=int(item["page"])))
            del page
    except Exception:
        return ()
    return tuple(found)


def at(ref: PageRef, x: float, y: float) -> Optional[Link]:
    """(x, y): düzenlemelerin kullandığı sayfa koordinatı."""
    return next((k for k in on_page(ref) if QRectF(k.box[0], k.box[1], k.box[2] - k.box[0], k.box[3] - k.box[1])
                 .adjusted(-1, -1, 1, 1).contains(x, y)), None)
