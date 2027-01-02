"""Hızlı paylaşma. Program internete çıkmaz; dosyayı bilgisayardaki uygulamaya veya tarayıcıya devreder.

WhatsApp ve Gmail dışarıdan dosya eklenmesine izin vermez. Bunlarda dosya panoya kopyalanıp uygulama açılır,
kullanıcı kişiyi seçip Ctrl+V'ye basar. Outlook (klasik) ve Telegram dosyayı doğrudan alır.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence
from urllib.parse import quote

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QGuiApplication

from core.config import data_dir
from core.lang import T_

MAIL_LIMIT = 25 * 1024 * 1024  # Gmail ve Outlook.com ek sınırı


class ShareError(Exception):
    """Kullanıcıya gösterilebilecek Türkçe hata."""


@dataclass(frozen=True)
class Target:
    key: str
    name: str
    icon: str              # uygulama kurulu değilse gösterilecek kendi simgemiz
    protocol: str = ""     # uygulamanın Windows'taki adresi (whatsapp:, tg:)
    mail: bool = False


TARGETS = (
    Target("whatsapp", "WhatsApp", "share-chat", "whatsapp"),
    Target("gmail", "Gmail", "share-mail", mail=True),
    Target("outlook", "Outlook", "share-mail", "outlook", mail=True),
    Target("telegram", "Telegram", "share-send", "tg"),
    Target("windows", T_("Windows ile Paylaş"), "share"),
    Target("copy", T_("Dosyayı Kopyala"), "copy"),
)
BY_KEY = {t.key: t for t in TARGETS}


def folder() -> Path:
    root = data_dir() / "paylasilan"
    root.mkdir(parents=True, exist_ok=True)
    return root


def new_copy(name: str) -> Path:
    """Kaydedilmemiş belgenin paylaşılacak kopyası için yer. Alıcı dosyayı kendi adıyla görür."""
    for n in range(1, 10000):
        place = folder() / f"{int(time.time())}-{n}"
        if not place.exists():
            place.mkdir()
            return place / name
    raise ShareError(T_("Paylaşılacak kopya için yer açılamadı."))


def new_folder() -> Path:
    """Henüz kaydedilmemiş sonuçlar için geçici klasör."""
    return new_copy("x").parent


def sweep(days: float = 2) -> None:
    """Eski paylaşım kopyalarını siler."""
    try:
        for place in folder().iterdir():
            if place.is_dir() and time.time() - place.stat().st_mtime > days * 86400:
                shutil.rmtree(place, ignore_errors=True)
    except OSError:
        pass


def to_clipboard(paths: Sequence) -> None:
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    QGuiApplication.clipboard().setMimeData(data)


# ------------------------------------------------------- uygulamayı bulma ve açma

def _association(protocol: str, what: int) -> str:
    """Windows'un bir adres türünü (whatsapp:, tg:) hangi uygulamayla açtığı."""
    if sys.platform != "win32" or not protocol:
        return ""
    import ctypes
    from ctypes import wintypes
    size = wintypes.DWORD(1024)
    text = ctypes.create_unicode_buffer(size.value)
    code = ctypes.windll.shlwapi.AssocQueryStringW(0x1000, what, protocol, None, text, ctypes.byref(size))
    return text.value if code == 0 else ""


def program(target: Target) -> str:
    """Uygulamanın exe dosyası."""
    path = _association(target.protocol, 2)
    return path if path and os.path.isfile(path) else ""


def app_id(target: Target) -> str:
    """Mağaza uygulamasının kimliği."""
    value = _association(target.protocol, 21)
    return value if "!" in value else ""


def outlook_classic() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Outlook.Application\CLSID"):
            return True
    except OSError:
        return False


def installed(target: Target) -> bool:
    return bool(app_id(target) or program(target) or target.key == "outlook" and outlook_classic())


def _open(address: str) -> None:
    if sys.platform == "win32":
        os.startfile(address)
    else:
        webbrowser.open(address)


# ------------------------------------------------------------------ paylaşma

def _whatsapp(paths) -> bool:
    to_clipboard(paths)
    _open("whatsapp://" if installed(BY_KEY["whatsapp"]) else "https://web.whatsapp.com/")
    return True


def _subject(paths) -> str:
    return quote(Path(paths[0]).stem if len(paths) == 1 else T_("{0} dosya").format(len(paths)))


def _gmail(paths) -> bool:
    to_clipboard(paths)
    _open(f"https://mail.google.com/mail/?view=cm&fs=1&su={_subject(paths)}")
    return True


def _outlook(paths) -> bool:
    if outlook_classic():
        import pythoncom
        from win32com.client import Dispatch
        try:
            mail = Dispatch("Outlook.Application").CreateItem(0)
            mail.Subject = Path(paths[0]).stem if len(paths) == 1 else T_("{0} dosya").format(len(paths))
            for path in paths:
                mail.Attachments.Add(str(path))
            mail.Display()
            return False
        except pythoncom.com_error:
            pass  # Outlook kurulu ama hesabı yok gibi durumlarda web'e düş
    to_clipboard(paths)
    _open(f"https://outlook.live.com/mail/0/deeplink/compose?subject={_subject(paths)}")
    return True


def _telegram(paths) -> bool:
    exe = program(BY_KEY["telegram"])
    if exe and len(paths) == 1:
        subprocess.Popen([exe, "-sendpath", str(paths[0])])
        return False
    to_clipboard(paths)
    _open("tg://" if installed(BY_KEY["telegram"]) else "https://web.telegram.org/")
    return True


def _windows(paths) -> bool:
    if sys.platform != "win32":
        raise ShareError(T_("Bu seçenek yalnızca Windows'ta çalışır."))
    if len(paths) > 1:
        raise ShareError(T_("Windows ile Paylaş tek dosyayla çalışır. Birden çok dosya için öbür seçenekleri kullan."))
    import pywintypes
    from win32com.shell import shell
    try:
        shell.ShellExecuteEx(fMask=0x0000000C, lpVerb="Windows.ModernShare", lpFile=str(paths[0]), nShow=1)
    except pywintypes.error as exc:
        raise ShareError(T_("Windows paylaşma penceresi açılamadı. WhatsApp, Gmail veya Dosyayı Kopyala'yı kullan.")) from exc
    return False


def _copy(paths) -> bool:
    to_clipboard(paths)
    return False


_ACTIONS: dict[str, Callable[[Sequence], bool]] = {
    "whatsapp": _whatsapp, "gmail": _gmail, "outlook": _outlook, "telegram": _telegram, "windows": _windows, "copy": _copy}


def send(key: str, paths: Sequence) -> bool:
    """Dosyaları uygulamaya devreder. True: dosya panoda, kullanıcının Ctrl+V'ye basması gerekir."""
    paths = [Path(p).resolve() for p in paths]
    missing = next((p for p in paths if not p.is_file()), None)
    if missing or not paths:
        raise ShareError(T_("“{0}” bulunamadı. Taşınmış veya silinmiş olabilir.").format(missing.name) if missing else T_("Paylaşılacak dosya yok."))
    try:
        return _ACTIONS[key](paths)
    except OSError as exc:
        raise ShareError(T_("{0} açılamadı: {1}").format(BY_KEY[key].name, exc.strerror or exc)) from exc


def too_big(key: str, paths: Sequence) -> bool:
    return BY_KEY[key].mail and sum(os.path.getsize(p) for p in paths) > MAIL_LIMIT


# ------------------------------------------------------- uygulamanın kendi simgesi

def app_icon(target: Target, size: int = 64) -> Optional[object]:
    """Bilgisayarda kurulu uygulamanın kendi simgesi (QImage). Kurulu değilse None."""
    if sys.platform != "win32":
        return None
    name = app_id(target)
    place = f"shell:AppsFolder\\{name}" if name else program(target)
    try:
        return _shell_image(place, size) if place else None
    except Exception:
        return None


def _shell_image(place: str, size: int):
    import ctypes
    from ctypes import wintypes

    from PySide6.QtGui import QImage

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    class HEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    ole, shell32, gdi, user = ctypes.windll.ole32, ctypes.windll.shell32, ctypes.windll.gdi32, ctypes.windll.user32
    iid = (ctypes.c_byte * 16)()
    ole.IIDFromString(ctypes.c_wchar_p("{BCC18B79-BA16-442F-80C4-8A59C30C463B}"), iid)  # IShellItemImageFactory
    factory = ctypes.c_void_p()
    shell32.SHCreateItemFromParsingName.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    if shell32.SHCreateItemFromParsingName(place, None, iid, ctypes.byref(factory)) != 0 or not factory:
        return None
    table = ctypes.cast(ctypes.cast(factory, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    get_image = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, SIZE, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(table[3])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])
    bitmap = ctypes.c_void_p()
    try:
        if get_image(factory, SIZE(size, size), 0x4, ctypes.byref(bitmap)) != 0 or not bitmap:  # yalnızca simge
            return None
    finally:
        release(factory)
    header = HEADER(ctypes.sizeof(HEADER), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = ctypes.create_string_buffer(size * size * 4)
    user.GetDC.restype = gdi.CreateCompatibleDC.restype = ctypes.c_void_p
    screen = user.GetDC(None)
    try:
        lines = gdi.GetDIBits(ctypes.c_void_p(screen), bitmap, 0, size, pixels, ctypes.byref(header), 0)
    finally:
        user.ReleaseDC(None, ctypes.c_void_p(screen))
        gdi.DeleteObject(bitmap)
    if lines != size:
        return None
    image = QImage(pixels.raw, size, size, size * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
    return None if image.allGray() and image.pixelColor(size // 2, size // 2).alpha() == 0 else image
