"""Dosya küçültme: sayfadaki büyük resimler yeniden boyutlandırılır, yazı ve çizgilere dokunulmaz.

Resimler Pillow ile, bütün işlemci çekirdekleri kullanılarak işlenir; MuPDF'in tek tek yaptığı aynı iş
kat kat uzun sürer. Bu dosya yardımcı işlemde de çalıştığı için PySide kullanmaz.
"""
from __future__ import annotations

import io
import os
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Optional

import pymupdf
from PIL import Image, ImageChops

Image.MAX_IMAGE_PIXELS = None


@dataclass
class _Picture:
    xref: int
    width: int
    height: int
    size: int               # dosyadaki bayt
    jpeg: Optional[bytes]   # doğrudan açılabilen JPEG
    pixels: Optional[tuple]  # (kip, baytlar)
    own_space: bool         # renk uzayı korunabilir
    mask: bool = False      # saydamlık maskesi (gölge, yumuşak kenar)


def _largest(doc) -> dict[int, float]:
    """Her resmin sayfalardaki en düşük çözünürlüklü (en büyük basılmış) kullanımının DPI değeri."""
    found: dict[int, float] = {}
    for page in doc:
        shown: dict[tuple[int, int], float] = {}
        for info in page.get_image_info():  # xrefs=True her resmi açıp özetlediği için çok yavaştır
            a, b, c, d = info["transform"][:4]
            wide, high = (a * a + b * b) ** 0.5, (c * c + d * d) ** 0.5
            if wide > 1 and high > 1:
                size = info["width"], info["height"]
                dpi = min(size[0] / wide, size[1] / high) * 72
                shown[size] = min(shown.get(size, dpi), dpi)
        for item in doc.get_page_images(page.number, full=True):
            dpi = shown.get((item[2], item[3]))  # aynı boyuttaki resimlerin en büyük basılanı esas alınır
            if dpi:
                found[item[0]] = min(found.get(item[0], dpi), dpi)
    return found


def _read(doc, xref: int) -> Optional[_Picture]:
    """Küçültülebilecek bir resimse okur; siyah-beyaz tarama ve özel türlere dokunulmaz."""
    def key(name: str) -> str:
        kind, value = doc.xref_get_key(xref, name)
        return "" if kind == "null" else value

    if key("ImageMask") == "true" or key("Decode") or key("Mask") or key("BitsPerComponent") == "1":
        return None
    kinds = key("Filter").strip("[] ")
    width, height = int(key("Width") or 0), int(key("Height") or 0)
    if not width or not height or "JBIG2" in kinds or "CCITT" in kinds:
        return None
    mask = key("SMask")
    if mask and doc.xref_get_key(int(mask.split()[0]), "Matte")[0] != "null":
        return None
    raw = doc.xref_stream_raw(xref)
    if kinds == "/DCTDecode":
        with Image.open(io.BytesIO(raw)) as im:
            if im.mode in ("RGB", "L"):
                return _Picture(xref, width, height, len(raw), raw, None, True)
    pix = pymupdf.Pixmap(doc, xref)
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    gray = pix.colorspace is not None and pix.colorspace.n == 1
    if not gray and (pix.colorspace is None or pix.colorspace.n != 3 or pix.colorspace.name != "DeviceRGB"):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return _Picture(xref, pix.width, pix.height, len(raw), None, ("L" if gray else "RGB", pix.samples), False)


def _work(picture: _Picture, ratio: float, quality: int):
    """Pillow işi; Python kilidini bıraktığı için çekirdeklere dağılır."""
    size = (max(1, round(picture.width * ratio)), max(1, round(picture.height * ratio)))
    if picture.jpeg:
        im = Image.open(io.BytesIO(picture.jpeg))
        if ratio < 1:
            im.draft(im.mode, size)
    else:
        mode, samples = picture.pixels
        im = Image.frombuffer(mode, (picture.width, picture.height), samples, "raw", mode, 0, 1)
    if im.size != size:
        im = im.resize(size, Image.Resampling.LANCZOS, reducing_gap=2.0)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality, optimize=True)
    data, kind = out.getvalue(), "/DCTDecode"
    if picture.mask:  # düz kenarlı maskede kayıpsız hali zaten daha küçüktür
        flat = zlib.compress(im.tobytes(), 9)
        if len(flat) <= len(data) * 1.2:
            data, kind = flat, "/FlateDecode"
    return data, size, im.mode, kind


def _write(doc, picture: _Picture, data: bytes, size, mode: str, kind: str) -> None:
    xref = picture.xref
    doc.update_stream(xref, data, compress=0)
    doc.xref_set_key(xref, "Filter", kind)
    doc.xref_set_key(xref, "DecodeParms", "null")
    doc.xref_set_key(xref, "Width", str(size[0]))
    doc.xref_set_key(xref, "Height", str(size[1]))
    doc.xref_set_key(xref, "BitsPerComponent", "8")
    if not picture.own_space:
        doc.xref_set_key(xref, "ColorSpace", "/DeviceGray" if mode == "L" else "/DeviceRGB")


def _shrink_images(doc, dpi: int, quality: int, step: Callable[[int], None]) -> int:
    jobs = []
    for xref, now in _largest(doc).items():
        ratio = dpi / now if now > dpi * 1.15 else 1.0
        jobs.append((xref, ratio, False))
        kind, value = doc.xref_get_key(xref, "SMask")
        if kind == "xref":
            jobs.append((int(value.split()[0]), ratio, True))
    changed, done, workers = 0, 0, max(2, os.cpu_count() or 2)
    with ThreadPoolExecutor(workers) as pool:
        queue: list = []

        def finish() -> None:
            nonlocal changed, done
            picture, future = queue.pop(0)
            done += 1
            step(round(95 * done / len(jobs)))
            try:
                data, size, mode, kind = future.result()
            except Exception:
                return  # bozuk resim olduğu gibi kalır
            if len(data) < picture.size * 0.95:
                _write(doc, picture, data, size, mode, kind)
                changed += not picture.mask

        for xref, ratio, mask in jobs:
            try:
                picture = _read(doc, xref)
            except Exception:
                picture = None
            if picture is None or picture.size < 2048 or (mask and (picture.jpeg or picture.pixels[0] != "L")):
                done += 1
                continue
            picture.mask = mask
            queue.append((picture, pool.submit(_work, picture, ratio, quality)))
            if len(queue) >= workers * 2:  # bellekte çok resim birikmesin
                finish()
        while queue:
            finish()
    return changed


def _look(doc) -> list:
    """Derin temizlikten sonra sayfaların aynı kaldığını doğrulamak için."""
    return [(page.get_text(), page.get_pixmap(dpi=36, alpha=False) if page.number < 40 else None) for page in doc]


def _same(before: list, after: list) -> bool:
    if len(before) != len(after):
        return False
    for (text, a), (other, b) in zip(before, after):
        if text != other:
            return False
        if a is None or a.samples == b.samples:
            continue
        if (a.width, a.height) != (b.width, b.height):
            return False
        x, y = (Image.frombytes("RGB", (p.width, p.height), p.samples) for p in (a, b))
        if max(high for _, high in ImageChops.difference(x, y).getextrema()) > 24:
            return False
    return True


def _open(data: bytes, password: str):
    doc = pymupdf.open(stream=data, filetype="pdf")
    if password:
        doc.authenticate(password)
    return doc


def _deep(data: bytes, password: str, protected: bool) -> Optional[bytes]:
    """Yazı tiplerinin hiç kullanılmayan harflerini ve sayfa kodundaki fazlalıkları atar.

    Metin veya görüntü değişirse vazgeçer.
    """
    doc = _open(data, password)
    try:
        before = _look(doc)
        if not doc.is_form_pdf:  # forma sonradan yazılacak harfler gerekebilir
            doc.subset_fonts()
        out = _save(doc, protected, True)
    except Exception:
        return None
    finally:
        doc.close()
    if len(out) >= len(data):
        return None
    check = _open(out, password)
    try:
        return out if _same(before, _look(check)) else None
    finally:
        check.close()


def _save(doc, protected: bool, deep: bool = False) -> bytes:
    small = doc.xref_length() < 15_000  # çok nesneli dosyada tekrar araması dakikalar sürer
    return doc.tobytes(garbage=(4 if deep else 3) if small else 2, clean=deep and small, deflate=True,
                       deflate_images=True, deflate_fonts=True, use_objstms=1,
                       encryption=pymupdf.PDF_ENCRYPT_KEEP if protected else pymupdf.PDF_ENCRYPT_NONE)


class Estimator:
    """Bütün dosyayı işlemeden sonucun boyutunu tahmin eder: birkaç resim gerçekten sıkıştırılır."""

    def __init__(self, data: bytes, password: str = "", samples: int = 6):
        doc = _open(data, password)
        try:
            shown = _largest(doc)
            masks = {}
            for xref, dpi in shown.items():
                kind, value = doc.xref_get_key(xref, "SMask")
                if kind == "xref":
                    masks[int(value.split()[0])] = dpi
            shown.update(masks)
            sizes = {x: int(doc.xref_get_key(x, "Length")[1] or 0) for x in shown}
            self.images = sum(sizes.values())
            self.rest = max(0, len(data) - self.images)
            self.picked: list[tuple[Optional[_Picture], float, int]] = []
            order = sorted(sizes, key=sizes.__getitem__, reverse=True)
            step, passed, target = self.images / samples if self.images else 0, 0, 0.0
            for xref in order:  # büyük resimler payları kadar temsil edilir
                passed += sizes[xref]
                if step and passed > target and len(self.picked) < samples:
                    try:
                        picture = _read(doc, xref)
                        if picture and xref in masks:
                            picture.mask = True
                            if picture.jpeg or picture.pixels[0] != "L":
                                picture = None
                    except Exception:
                        picture = None
                    self.picked.append((picture, shown[xref], sizes[xref]))
                    while target < passed:
                        target += step
            self.trimmed = max(0, self.rest - self._font_savings(doc))
        finally:
            doc.close()

    @staticmethod
    def _font_savings(doc) -> int:
        """Kullanılmayan harfler atılınca kazanılacak yer; yalnızca bu kopyada denenir."""
        if doc.is_form_pdf or doc.xref_length() > 15_000:
            return 0

        def fonts() -> int:
            found = {int(value.split()[0]) for x in range(1, doc.xref_length())
                     for kind, value in (doc.xref_get_key(x, k) for k in ("FontFile", "FontFile2", "FontFile3"))
                     if kind == "xref"}
            return sum(len(zlib.compress(doc.xref_stream(x) or b"", 1)) for x in found)
        try:
            before = fonts()
            if before < 30_000:
                return 0
            doc.subset_fonts()
            return max(0, before - fonts())
        except Exception:
            return 0

    def size(self, dpi: Optional[int], quality: int) -> int:
        if not dpi or not self.picked:
            return self.trimmed + self.images
        old = new = 0
        for picture, now, size in self.picked:
            old += size
            smaller = size
            if picture and size >= 2048:
                try:
                    data = _work(picture, dpi / now if now > dpi * 1.15 else 1.0, quality)[0]
                    smaller = len(data) if len(data) < size * 0.95 else size
                except Exception:
                    pass
            new += smaller
        return round(self.trimmed + self.images * new / old)


def contents(data: bytes, password: str = "") -> dict[str, int]:
    """Dosyada yeri ne tutuyor: resimler, yazı tipleri, geri kalan (bayt)."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        if password:
            doc.authenticate(password)
        fonts = set()
        found = {"images": 0, "fonts": 0}
        for xref in range(1, doc.xref_length()):
            for name in ("FontFile", "FontFile2", "FontFile3"):
                kind, value = doc.xref_get_key(xref, name)
                if kind == "xref":
                    fonts.add(int(value.split()[0]))
        for xref in range(1, doc.xref_length()):
            if xref in fonts or doc.xref_get_key(xref, "Subtype")[1] == "/Image":
                size = doc.xref_get_key(xref, "Length")[1]
                found["fonts" if xref in fonts else "images"] += int(size) if size.isdigit() else 0
        found["other"] = max(0, len(data) - sum(found.values()))
        return found
    finally:
        doc.close()


def shrink(data: bytes, password: str, dpi: Optional[int], quality: int, protected: bool,
           step: Callable[[int], None] = lambda n: None, trim: bool = True) -> tuple[bytes, int]:
    """(küçük dosya, küçültülen resim sayısı)"""
    doc = _open(data, password)
    try:
        changed = _shrink_images(doc, dpi, quality, step) if dpi else 0
        out = _save(doc, protected)
    finally:
        doc.close()
    if trim:
        out = _deep(out, password, protected) or out
    step(100)
    return out, changed
