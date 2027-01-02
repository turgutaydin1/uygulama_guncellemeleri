"""Geliştirmeyi destekleme adresi ve karekodu. Karekod bilgisayarda üretilir, internet gerekmez."""
from __future__ import annotations

import io
from urllib.parse import urlparse

from core import settings
from core.config import SUPPORT_URL

HOSTS = {"buymeacoffee.com", "www.buymeacoffee.com", "github.com", "www.github.com"}


def valid(url) -> bool:
    try:
        parts = urlparse(url) if isinstance(url, str) and len(url) < 300 else None
        return bool(parts) and parts.scheme == "https" and parts.hostname in HOSTS and parts.port in (None, 443) \
            and not parts.username and len(parts.path) > 1
    except ValueError:
        return False


def address() -> str:
    """İmzalı güncelleme bilgisinde yeni bir adres geldiyse o, yoksa programdaki."""
    fresh = settings.support_url()
    return fresh if valid(fresh) else SUPPORT_URL


def qr_png(url: str) -> bytes:
    """Siyah beyaz, çevresinde okunması için gereken beyaz boşluk olan karekod."""
    import qrcode
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=16, border=4)
    code.add_data(url)
    code.make(fit=True)
    out = io.BytesIO()
    code.make_image(fill_color="black", back_color="white").save(out, "PNG")
    return out.getvalue()
