"""Kayıtlı imza ve kaşeler. Yalnızca bu bilgisayarda, kullanıcının uygulama klasöründe durur."""
from __future__ import annotations

import io
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from core.config import data_dir
from core.pdf_document import PdfError
from core.lang import T_

MAX_SIDE = 1600


def folder() -> Path:
    root = data_dir() / "imzalar"
    root.mkdir(parents=True, exist_ok=True)
    return root


def saved() -> list[Path]:
    return sorted(folder().glob("*.png"), reverse=True)


def add(png: bytes) -> Path:
    path = folder() / f"{time.time_ns()}.png"
    path.write_bytes(png)
    return path


def remove(path: Path) -> None:
    path.unlink(missing_ok=True)


def from_photo(path) -> bytes:
    """Beyaz kâğıttaki imza/kaşe fotoğrafını, zemini saydam PNG'ye çevirir."""
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
    except Exception as exc:
        raise PdfError(T_("Resim açılamadı.")) from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    if image.getchannel("A").getextrema()[0] > 250:  # zaten saydam değilse zemini ayıkla
        r, g, b, _ = image.split()
        darkest = ImageChops.darker(ImageChops.darker(r, g), b)
        counts = darkest.histogram()
        paper = max(range(100, 256), key=lambda v: counts[v])  # en yaygın açık ton kâğıttır
        low, high = paper * 0.45, paper * 0.88
        image.putalpha(darkest.point(lambda v: 255 if v <= low else 0 if v >= high
                                     else round(255 * (high - v) / (high - low))))
    return trim(image)


def trim(image: Image.Image) -> bytes:
    box = image.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box:
        raise PdfError(T_("Resimde imza veya kaşe bulunamadı."))
    pad = 4
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(image.width, box[2] + pad), min(image.height, box[3] + pad))
    out = io.BytesIO()
    image.crop(box).save(out, "PNG")
    return out.getvalue()
