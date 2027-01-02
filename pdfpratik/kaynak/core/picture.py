"""Sayfaya eklenecek resmi hazırlar: telefonun yan çektiği fotoğrafı düzeltir, gereksiz büyüklüğü azaltır."""
from __future__ import annotations

import io

from PIL import Image, ImageOps

from core.pdf_document import PdfError
from core.lang import T_

MAX_SIDE = 2400  # A4 genişliğinde yaklaşık 290 DPI


def prepare(path) -> bytes:
    """`path` dosya yolu veya bayt akışıdır. Saydam resim PNG, ötekiler JPG olarak döner."""
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            clear = "A" in image.getbands() or "transparency" in image.info
            image = image.convert("RGBA" if clear else "RGB")
    except Exception as exc:
        raise PdfError(T_("Resim açılamadı. Dosya bozuk olabilir.")) from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    if clear:
        image.save(out, "PNG", optimize=True)
    else:
        image.save(out, "JPEG", quality=92)
    return out.getvalue()
