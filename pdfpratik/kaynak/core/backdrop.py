"""Sayfa arka planı: düz renk veya sayfayı tam kaplayan resim. Yazıların ve çizimlerin altına konur."""
from __future__ import annotations

import io
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Optional

from core.pdf_document import MUPDF_LOCK, PageRef, _ids

LONGEST = 2400   # resmin uzun kenarı (piksel): A4'te yaklaşık 200 nokta, dosya şişmez
MARK = "PPArka"  # kendi koyduğumuz arka plan resmi; taranmış sayfa sanılmasın
FULL = 0.25      # sayfanın boş yeri bundan azsa arka plan pek görünmez


@dataclass(frozen=True)
class Backdrop:
    color: Optional[tuple[float, float, float]] = None
    image: Optional[bytes] = None
    strength: int = 100  # resmin koyuluğu, yüzde

    @property
    def empty(self) -> bool:
        return self.color is None and self.image is None


@lru_cache(maxsize=6)
def cover(data: bytes, width: int, height: int, strength: int = 100) -> bytes:
    """Resmi oranını bozmadan sayfa biçiminde kırpar, istenirse beyaza doğru soldurur (JPEG)."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA")
        k = max(width / im.width, height / im.height)          # bir resim noktası kaç puntoya gelir
        cut = (min(im.width, round(width / k)), min(im.height, round(height / k)))
        left, top = (im.width - cut[0]) // 2, (im.height - cut[1]) // 2
        im = im.crop((left, top, left + max(1, cut[0]), top + max(1, cut[1])))
        im.thumbnail((LONGEST, LONGEST))
        paper = Image.new("RGB", im.size, "white")
        paper.paste(im, mask=im.getchannel("A").point(lambda a: a * strength // 100))
        out = io.BytesIO()
        paper.save(out, "JPEG", quality=88)
        return out.getvalue()


def upright(data: bytes, turn: int) -> bytes:
    """Dönük sayfaya konmuş resmin, o sayfada göründüğü hali."""
    from PIL import Image
    if not turn:
        return data
    with Image.open(io.BytesIO(data)) as im:
        out = io.BytesIO()
        im.convert("RGBA").rotate(-turn, expand=True).save(out, "PNG")
        return out.getvalue()


def readable(data: bytes) -> bool:
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
        return True
    except Exception:
        return False


def mark(doc, xref: int) -> None:
    doc.xref_set_key(xref, MARK, "true")


def marked(doc, xref: int) -> bool:
    return xref > 0 and doc.xref_get_key(xref, MARK)[1] == "true"


def paint(page, box, size: tuple[float, float], turn: int, back: Backdrop, known: dict) -> None:
    """`box`: sayfanın tamamı (çizim koordinatı). `known`: aynı resim dosyaya bir kez gömülsün diye."""
    if back.image:
        key = (round(size[0]), round(size[1]))
        source = {"xref": known[key]} if key in known else {"stream": cover(back.image, *key, back.strength)}
        known[key] = page.insert_image(box, **source, rotate=turn, keep_proportion=False, overlay=False)
        mark(page.parent, known[key])
    elif back.color is not None:
        page.draw_rect(box, color=None, fill=back.color, overlay=False)


def free_share(ref: PageRef) -> float:
    """Sayfanın ne kadarı gerçekten boş? Taranmış veya boyalı sayfada 0'a yakındır."""
    import numpy as np

    with MUPDF_LOCK:
        view, index = ref.view
        page = view.doc[index]
        pix = page.get_pixmap(dpi=36, alpha=True)
        seen = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, pix.n - 1::pix.n]
        share = float((seen < 128).mean())
        del page, pix
    return share


def closed(ref: PageRef, without: int | None = None) -> bool:
    """Sayfanın zemini dolu mu? Üzerindeki arka plan ve `without` sırasındaki resim sayılmaz."""
    rest = tuple(e for n, e in enumerate(ref.edits) if n != without and not getattr(e, "behind", False))
    return free_share(replace(ref, edits=rest, look=next(_ids)) if rest != ref.edits else ref) < FULL
