"""Tarayıcı cihazından belge alma (Windows Görüntü Alma, WIA). Cihazın kendi Windows sürücüsü yeterlidir."""
from __future__ import annotations

import io
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import pymupdf

from core.pdf_document import MUPDF_LOCK, PdfError
from core.lang import T_

COLORS = ((T_("Renkli"), 1), (T_("Gri"), 2), (T_("Siyah beyaz"), 4))
QUALITIES = ((150, T_("Hızlı (150 DPI)")), (200, T_("Normal (200 DPI)")), (300, T_("Yüksek (300 DPI, OCR için)")), (600, T_("Çok yüksek (600 DPI)")))
_PNG = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}"
_BMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
_FEEDER, _FLATBED, _DUPLEX = 1, 2, 4
_PAPER_EMPTY = 0x80210003
_ERRORS = {
    0x80210002: T_("Kâğıt sıkıştı. Tarayıcıyı kontrol et."),
    0x80210003: T_("Besleyicide kâğıt yok."),
    0x80210004: T_("Tarayıcının kâğıt düzeninde bir sorun var. Kâğıdı yeniden yerleştir."),
    0x80210005: T_("Tarayıcı çevrimdışı. Açık ve bağlı olduğundan emin ol."),
    0x80210006: T_("Tarayıcı meşgul. Başka bir program kullanıyor olabilir."),
    0x80210007: T_("Tarayıcı ısınıyor. Biraz bekleyip yeniden dene."),
    0x80210008: T_("Tarayıcı müdahale bekliyor. Kapağını ve kâğıdını kontrol et."),
    0x8021000A: T_("Tarayıcıyla bağlantı kesildi."),
    0x80210015: T_("Tarayıcı bulunamadı."),
    0x80210016: T_("Tarayıcının kapağı açık."),
}


@dataclass(frozen=True)
class Device:
    key: str
    name: str


@dataclass(frozen=True)
class Order:
    device: str
    color: int = 1
    dpi: int = 200
    feeder: bool = False
    duplex: bool = False


class _Com:
    def __enter__(self):
        import pythoncom
        pythoncom.CoInitialize()
        return self

    def __exit__(self, *_):
        import pythoncom
        pythoncom.CoUninitialize()


def devices() -> list[Device]:
    if sys.platform != "win32":
        return []
    from win32com.client import Dispatch
    with _Com():
        manager = Dispatch("WIA.DeviceManager")
        return [Device(info.DeviceID, str(_value(info, "Name") or T_("Tarayıcı")))
                for info in manager.DeviceInfos if info.Type == 1]


def _value(owner, name):
    try:
        return owner.Properties(name).Value
    except Exception:
        return None


def _set(owner, number: int, value) -> bool:
    """Cihaz bir ayarı desteklemiyorsa kendi varsayılanıyla devam edilir."""
    try:
        for item in owner.Properties:
            if item.PropertyID == number:
                item.Value = value
                return True
    except Exception:
        pass
    return False


def _get(owner, number: int, default: int = 0) -> int:
    try:
        return next((int(p.Value) for p in owner.Properties if p.PropertyID == number), default)
    except Exception:
        return default


def _code(exc) -> int:
    info = getattr(exc, "excepinfo", None)
    number = info[5] if info and len(info) > 5 and info[5] else getattr(exc, "hresult", 0)
    return int(number or 0) & 0xFFFFFFFF


def scan(order: Order, page_done: Callable[[int], None] = lambda n: None,
         stopped: Callable[[], bool] = lambda: False) -> list[bytes]:
    """Taranan sayfalar (PNG/BMP baytları). Besleyicide kâğıt bitene kadar sürer."""
    if sys.platform != "win32":
        raise PdfError(T_("Tarama yalnızca Windows'ta çalışır."))
    from win32com.client import Dispatch
    with _Com():
        return _scan(Dispatch("WIA.DeviceManager"), order, page_done, stopped)


def _scan(manager, order: Order, page_done, stopped) -> list[bytes]:
    pages: list[bytes] = []
    try:
        info = next((i for i in manager.DeviceInfos if i.DeviceID == order.device), None)
        if info is None:
            raise PdfError(T_("Tarayıcı bulunamadı. Açık ve bağlı olduğundan emin olup listeyi yenile."))
        device = info.Connect()
        if order.feeder:
            _set(device, 3088, _FEEDER | (_DUPLEX if order.duplex else 0))
        else:
            _set(device, 3088, _FLATBED)
        _set(device, 3096, 1)  # her aktarmada bir sayfa
        item = device.Items(1)
        _set(item, 6146, order.color)
        _set(item, 6147, order.dpi)
        _set(item, 6148, order.dpi)
        # Çözünürlük değişince tarama alanı eski piksel sayısında kalır; A4 veya cam boyu istenir.
        wide, high = _get(device, 3074), _get(device, 3075)  # cam boyu, binde bir inç
        width = min(8270, wide) if wide else 8270
        height = min(11690, high) if high else 11690
        _set(item, 6149, 0)
        _set(item, 6150, 0)
        _set(item, 6151, width * order.dpi // 1000)
        _set(item, 6152, height * order.dpi // 1000)
        while not stopped():
            try:
                try:
                    image = item.Transfer(_PNG)
                except Exception as exc:
                    if _code(exc) in _ERRORS:
                        raise
                    image = item.Transfer(_BMP)  # bazı sürücüler yalnızca BMP verir
            except Exception as exc:
                if pages and _code(exc) == _PAPER_EMPTY:
                    break
                raise
            with tempfile.TemporaryDirectory(prefix="pdfpratik_", ignore_cleanup_errors=True) as folder:
                target = Path(folder) / "sayfa.img"
                image.SaveFile(str(target))
                pages.append(target.read_bytes())
            page_done(len(pages))
            if not order.feeder:
                break
        return pages
    except PdfError:
        raise
    except Exception as exc:
        if pages:  # yarıda kesilse de taranmış sayfalar kaybolmasın
            return pages
        raise PdfError(_ERRORS.get(_code(exc), T_("Tarama yapılamadı: {0}").format(exc))) from exc


def packed(image, mono: bool = False) -> bytes:
    """Düzeltilmiş sayfa (RGB dizi) için en uygun dosya: siyah beyazda PNG, renksizde gri JPG, ötekilerde renkli JPG."""
    import numpy as np
    from PIL import Image

    im, buf = Image.fromarray(image), io.BytesIO()
    if mono:
        im.convert("L").point(lambda v: 255 if v > 160 else 0).convert("1").save(buf, "PNG", optimize=True)
        return buf.getvalue()
    few = np.asarray(im.resize((max(1, im.width // 8), max(1, im.height // 8)))).astype(int)
    if (few.max(axis=2) - few.min(axis=2) > 24).mean() < 0.0004:
        im = im.convert("L")
    im.save(buf, "JPEG", quality=87)
    return buf.getvalue()


def to_pdf(images: Sequence[tuple[bytes, float]]) -> bytes:
    """Taranan (görüntü, DPI) çiftlerinden gerçek kâğıt boyunda PDF."""
    from PIL import Image

    out = pymupdf.open()
    try:
        for data, dpi in images:
            with Image.open(io.BytesIO(data)) as im:
                buf = io.BytesIO()
                if im.format == "JPEG":
                    buf.write(data)
                elif im.mode == "1":
                    im.save(buf, "PNG", optimize=True)
                else:
                    im.convert("L" if im.mode == "L" else "RGB").save(buf, "JPEG", quality=85)
                w, h = im.width * 72 / dpi, im.height * 72 / dpi
            with MUPDF_LOCK:
                page = out.new_page(width=w, height=h)
                page.insert_image(page.rect, stream=buf.getvalue())
        with MUPDF_LOCK:
            return out.tobytes(deflate=True)
    finally:
        with MUPDF_LOCK:
            out.close()
