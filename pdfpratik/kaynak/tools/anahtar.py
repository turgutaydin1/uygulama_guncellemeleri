"""Güncelleme imza anahtarı.

Gizli anahtar proje klasörünün DIŞINDA, kullanıcının klasöründeki `.pdfpratik_imza` içinde durur; hiçbir pakete girmez.
Programa yalnızca genel anahtar (assets/guncelleme_anahtari.pub) eklenir.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "assets" / "guncelleme_anahtari.pub"
SECRET = Path.home() / ".pdfpratik_imza" / "pdfpratik_ed25519_private.pem"


class KeyProblem(Exception):
    pass


def public_of(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode("ascii")


def load(secret: Path = SECRET, public: Path = PUBLIC) -> tuple[Ed25519PrivateKey, bool]:
    """Anahtarı okur; hiç yoksa bir kez üretir. İkinci değer: yeni mi üretildi."""
    known = public.read_text(encoding="ascii").strip() if public.exists() else ""
    if secret.exists():
        key = ser.load_pem_private_key(secret.read_bytes(), None)
        if known and public_of(key) != known:
            raise KeyProblem("Bilgisayardaki gizli anahtar programdaki genel anahtarla eşleşmiyor. Yedeğindeki doğru anahtarı koy.")
        if not known:
            public.write_text(public_of(key), encoding="ascii")
        return key, False
    if known:  # yenisini üretmek, dağıtılmış programların güncellemesini kalıcı olarak bozar
        raise KeyProblem(f"Gizli anahtar bulunamadı. Yedeğini şuraya geri koy: {secret}")
    key = Ed25519PrivateKey.generate()
    secret.parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    public.write_text(public_of(key), encoding="ascii")
    return key, True
