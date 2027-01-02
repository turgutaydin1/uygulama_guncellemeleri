"""Programın dili. Anahtar Türkçe metnin kendisidir: çevirisi yoksa Türkçe görünür, hiçbir yer boş kalmaz."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from core.config import ASSETS_DIR

LANG_DIR = ASSETS_DIR / "lang"
HOME = "tr"


@dataclass(frozen=True)
class Language:
    code: str
    name: str          # kendi dilindeki adı
    turkish: str       # Türkçe adı
    rtl: bool = False  # sağdan sola yazılır mı


LANGUAGES = (
    Language("tr", "Türkçe", "Türkçe"),
    Language("en", "English", "İngilizce"),
    Language("ar", "العربية", "Arapça", rtl=True),
    Language("es", "Español", "İspanyolca"),
    Language("ru", "Русский", "Rusça"),
    Language("pt", "Português", "Portekizce"),
)
BY_CODE = {lang.code: lang for lang in LANGUAGES}

_table: dict[str, str] = {}
_current = HOME


def _rtl_start(text: str) -> str:
    """Arapça cümle "PDF" gibi Latin bir kelimeyle başlasa da sağdan sola dizilsin diye başına görünmez işaret koyar."""
    first = re.search(r"[A-Za-z{\u0600-\u06FF<]", text)
    if not first or first[0] == "<" or "\u0600" <= first[0] <= "\u06FF" or " - " in text:
        return text
    return "\u200f" + text if re.search(r"[\u0600-\u06FF]{2}", text) else text


def T_(text: str) -> str:
    """Metni seçili dile çevirir. Çevirisi yoksa Türkçe döner."""
    return _table.get(text) or text


def current() -> Language:
    return BY_CODE[_current]


def rtl() -> bool:
    return current().rtl


def use(code: str) -> None:
    """Dili değiştirir. Bilinmeyen dil veya eksik dosya Türkçeye döner."""
    global _table, _current
    _current, _table = (code if code in BY_CODE else HOME), {}
    if _current == HOME:
        return
    try:
        loaded = json.loads((LANG_DIR / f"{_current}.json").read_text(encoding="utf-8"))
        _table = {k: _rtl_start(v) if rtl() else v for k, v in loaded.items()
                  if isinstance(k, str) and isinstance(v, str) and v}
    except (OSError, ValueError):
        _table = {}


def keep(text: str) -> str:
    """"29 KB" gibi kısa bir parça Arapça cümlenin içinde ters dönmesin."""
    return f"\u2066{text}\u2069" if rtl() else text


def every_language(text: str) -> set[str]:
    """Metnin bütün dillerdeki karşılıkları. Dil değişince geride kalan dosyaları bulmak için."""
    found = {text}
    for language in LANGUAGES:
        try:
            table = json.loads((LANG_DIR / f"{language.code}.json").read_text(encoding="utf-8"))
            found.add(str(table.get(text) or text))
        except (OSError, ValueError):
            pass
    return found


def ready(code: str) -> bool:
    """Bu dilin çevirisi var mı? (Türkçe her zaman vardır.)"""
    return code == HOME or (LANG_DIR / f"{code}.json").exists()


def available() -> tuple[Language, ...]:
    return tuple(lang for lang in LANGUAGES if ready(lang.code))


def guessed(tags) -> str:
    """Windows'un dilinden (ör. "es-ES") programın dili. Bilinmeyen dilde İngilizce, o da yoksa Türkçe."""
    for tag in tags:
        code = str(tag).replace("_", "-").split("-")[0].lower()
        if code in BY_CODE and ready(code):
            return code
    return "en" if ready("en") else HOME
