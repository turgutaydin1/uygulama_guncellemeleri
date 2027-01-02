"""Kalıcı kullanıcı ayarları: tema ve son açılan dosyalar."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta

from PySide6.QtCore import QSettings

from core.config import DEFAULT_THEME, PORTABLE, data_dir
from core.version import APP_NAME

MAX_RECENT = 8
MAX_PLACES = 100  # kaldığı sayfa hatırlanan belge sayısı


def _store() -> QSettings:
    if PORTABLE:  # bilgisayarın kayıt defterine dokunmaz
        return QSettings(str(data_dir() / "ayarlar.ini"), QSettings.Format.IniFormat)
    return QSettings(APP_NAME, APP_NAME)


def theme() -> str:
    value = _store().value("theme", DEFAULT_THEME)
    return value if value in ("light", "dark") else DEFAULT_THEME


def set_theme(name: str) -> None:
    _store().setValue("theme", name)


def language() -> str:
    """Seçili dil. Hiç seçilmemişse boş döner: açılışta Windows'un dili kullanılır."""
    return str(_store().value("language", "") or "")


def set_language(code: str) -> None:
    _store().setValue("language", code)


def check_updates() -> bool:
    return str(_store().value("check_updates", False)).lower() == "true"


def set_check_updates(on: bool) -> None:
    _store().setValue("check_updates", on)


def update_asked() -> bool:
    """Açılışta sürüm denetimi istenip istenmediği soruldu mu?"""
    return _store().contains("check_updates")


def update_seen() -> str:
    """En son görülen imzalı sürüm bilgisinin tarihi: eskisi yeniden sunulursa kabul edilmez."""
    return str(_store().value("update_seen", "") or "")


def support_url() -> str:
    return str(_store().value("support_url", "") or "")


def set_support_url(url: str) -> None:
    _store().setValue("support_url", url)


def set_update_seen(stamp: str) -> None:
    _store().setValue("update_seen", stamp)


def remind_update_later(days: int = 3) -> None:
    """Açılıştaki güncelleme penceresi birkaç gün çıkmaz; elle kontrol her zaman çalışır."""
    _store().setValue("update_after", (date.today() + timedelta(days=days)).isoformat())


def update_reminder_due() -> bool:
    return date.today().isoformat() >= str(_store().value("update_after", ""))


def tips_on() -> bool:
    return str(_store().value("tips", True)).lower() == "true"


def set_tips(on: bool) -> None:
    _store().setValue("tips", on)


def closed_tips() -> list[str]:
    value = _store().value("closed_tips", [])
    return [value] if isinstance(value, str) else list(value or [])


def close_tip(key: str) -> None:
    _store().setValue("closed_tips", sorted({*closed_tips(), key}))


def reset_tips() -> None:
    _store().setValue("closed_tips", [])


def shell_menu() -> bool:
    return str(_store().value("shell_menu", True)).lower() == "true"


def set_shell_menu(on: bool) -> None:
    _store().setValue("shell_menu", on)


def recovery_on() -> bool:
    return str(_store().value("recovery", True)).lower() == "true"


def set_recovery(on: bool) -> None:
    _store().setValue("recovery", on)


def recent_files() -> list[str]:
    value = _store().value("recent", [])
    return [value] if isinstance(value, str) else list(value or [])


def add_recent(path) -> None:
    path = os.path.abspath(str(path))
    rest = [p for p in recent_files() if os.path.normcase(p) != os.path.normcase(path)]
    _store().setValue("recent", ([path] + rest)[:MAX_RECENT])


def remove_recent(path) -> None:
    _store().setValue("recent", [p for p in recent_files() if p != str(path)])


def clear_recent() -> None:
    _store().setValue("recent", [])
    _store().setValue("places", "{}")


def resume_on() -> bool:
    return str(_store().value("resume", True)).lower() == "true"


def set_resume(on: bool) -> None:
    _store().setValue("resume", on)


def _json(key: str) -> dict:
    try:
        value = json.loads(str(_store().value(key, "{}") or "{}"))
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def last_page(path) -> int:
    """Belgede en son bakılan sayfanın sırası."""
    try:
        return max(0, int(_json("places").get(os.path.normcase(os.path.abspath(str(path))), 0)))
    except (TypeError, ValueError):
        return 0


def set_last_page(path, page: int) -> None:
    key, places = os.path.normcase(os.path.abspath(str(path))), _json("places")
    places.pop(key, None)
    if page > 0:
        places[key] = page
    _store().setValue("places", json.dumps(dict(list(places.items())[-MAX_PLACES:])))


def scan_choices() -> dict:
    """Tarayıcı penceresinde en son kullanılan ayarlar."""
    return _json("scan")


def set_scan_choices(choices: dict) -> None:
    _store().setValue("scan", json.dumps(choices))


def menus() -> dict:
    """Kullanıcının menü düzeni: dizi adı -> sıra. Boşsa ilk düzen kullanılır."""
    return _json("menus")


def set_menus(order: dict) -> None:
    _store().setValue("menus", json.dumps(order))


VIEW_PLACES = ("bottom", "left", "right")


def view_place() -> str:
    """Sayfa numarası ve boyut çubuğunun yeri."""
    place = str(_store().value("view_place", "bottom"))
    return place if place in VIEW_PLACES else "bottom"


def set_view_place(place: str) -> None:
    _store().setValue("view_place", place)


def view_hides() -> bool:
    """Çubuk, fare bir süre oynamayınca gizlensin mi."""
    return str(_store().value("view_hides", True)).lower() == "true"


def set_view_hides(on: bool) -> None:
    _store().setValue("view_hides", on)
