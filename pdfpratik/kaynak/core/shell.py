"""Windows sağ tık menüsü ve programın tek pencerede toplanması.

Windows seçilen her dosya için programı ayrı ayrı başlatır. Bunlar burada beklenip tek işte toplanır.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Iterable
from core.lang import T_

PDF = (".pdf",)
OFFICE = (".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt")
IMAGES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp")
FLAG = "--sag"
KEY = "PDFPratik"

ACTIONS = {
    "ac": T_("PDFPratik ile aç"),
    "birlestir": T_("Birleştir (tek PDF yap)"),
    "sikistir": T_("Sıkıştır"),
    "sifrele": T_("Şifrele"),
    "word": T_("Word yap (.docx)"),
    "excel": T_("Excel yap (.xlsx)"),
    "resim": T_("Resim yap (.jpg)"),
    "yazdir": T_("Yazdır"),
    "pdf": T_("PDF'e çevir"),
    "paylas": T_("Paylaş…"),
}
MENUS = {  # her türde sırasıyla çıkanlar
    PDF: ("ac", "birlestir", "sikistir", "sifrele", "word", "excel", "resim", "yazdir", "paylas"),
    OFFICE: ("pdf", "birlestir", "paylas"),
    IMAGES: ("pdf", "birlestir", "paylas"),
}


def command() -> str:
    """Programı başlatan komut; sonuna işlem ve dosya eklenir."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")
    main = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{quiet if quiet.exists() else python}" "{main}"'


def icon() -> str:
    return sys.executable if getattr(sys, "frozen", False) else \
        str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "pdfpratik_icon.ico")


def entries() -> list[tuple[str, dict[str, str]]]:
    """Kayıt defterine yazılacaklar: (HKCU altındaki yol, {ad: değer})."""
    found = []
    for kinds, actions in MENUS.items():
        for ext in kinds:
            root = rf"Software\Classes\SystemFileAssociations\{ext}\shell\{KEY}"
            found.append((root, {"MUIVerb": KEY, "Icon": icon(), "SubCommands": "", "MultiSelectModel": "Player"}))
            for n, action in enumerate(actions):
                verb = rf"{root}\shell\{n:02}_{action}"
                found.append((verb, {"MUIVerb": ACTIONS[action], "MultiSelectModel": "Player"}))
                found.append((rf"{verb}\command", {"": f'{command()} {FLAG} {action} "%1"'}))
    return found


def _delete_tree(winreg, path: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
            children = []
            while True:
                try:
                    children.append(winreg.EnumKey(key, len(children)))
                except OSError:
                    break
    except OSError:
        return
    for child in children:
        _delete_tree(winreg, rf"{path}\{child}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


def _send_to_dir() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "SendTo"


def _send_to() -> Path:
    """Gönder menüsündeki kısayol: karışık türde dosyalar seçilince de çalışır."""
    return _send_to_dir() / (T_("PDFPratik ile tek PDF yap") + ".lnk")


def _old_send_to() -> list[Path]:
    """Dil değişince başka dilde kurulmuş kısayol ortada kalmasın."""
    from core.lang import every_language
    return [_send_to_dir() / (name + ".lnk") for name in every_language("PDFPratik ile tek PDF yap")]


def _notify(ctypes) -> None:
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # menü hemen güncellensin


def install() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    import winreg
    remove(notify=False)
    for path, values in entries():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    try:
        import pythoncom
        from win32com.client import Dispatch
        pythoncom.CoInitialize()
        parts = re.findall(r'"([^"]*)"', command())
        link = Dispatch("WScript.Shell").CreateShortcut(str(_send_to()))
        link.TargetPath = parts[0]
        link.Arguments = " ".join([*(f'"{p}"' for p in parts[1:]), FLAG, "birlestir"])
        link.IconLocation = icon()
        link.Save()
    except Exception:
        pass  # Gönder menüsü olmasa da sağ tık menüsü çalışır
    _notify(ctypes)
    return True


def remove(notify: bool = True) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    import winreg
    for kinds in MENUS:
        for ext in kinds:
            _delete_tree(winreg, rf"Software\Classes\SystemFileAssociations\{ext}\shell\{KEY}")
    try:
        for link in _old_send_to():
            link.unlink(missing_ok=True)
    except OSError:
        pass
    if notify:
        _notify(ctypes)


def installed() -> bool:
    """Menü bu programı mı başlatıyor? Klasör taşındıysa False döner."""
    if sys.platform != "win32":
        return False
    import winreg
    for path, values in entries():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                if any(winreg.QueryValueEx(key, name)[0] != value for name, value in values.items()):
                    return False
        except OSError:
            return False
    return True


# ------------------------------------------------------------- dosyaları toplama

def queue_folder() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "PDFPratik" / "sira"
    root.mkdir(parents=True, exist_ok=True)
    return root


def natural(path: str) -> list:
    """Dosya 2, Dosya 10'dan önce gelsin."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", os.path.basename(path))]


def collect(action: str, paths: Iterable[str], quiet: float = 0.8, root: Path | None = None) -> list[str] | None:
    """Aynı anda başlatılan kopyaların dosyalarını toplar. İşi başka bir kopya üstlendiyse None döner."""
    root = root or queue_folder()
    for old in root.iterdir():  # yarıda kalmış eski kalıntılar
        try:
            if time.time() - old.stat().st_mtime > 60:
                old.unlink()
        except OSError:
            pass
    ticket = root / f"{action}-{uuid.uuid4().hex}.json"
    draft = ticket.with_suffix(".yeni")
    draft.write_text(json.dumps([os.path.abspath(p) for p in paths]), encoding="utf-8")
    os.replace(draft, ticket)
    lock = root / f"{action}.kilit"
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            if not ticket.exists():
                return None  # dosyamızı öbür kopya aldı
            try:
                if time.time() - lock.stat().st_mtime > 5:  # öbür kopya yarıda kapanmış
                    lock.unlink()
            except OSError:
                pass
            time.sleep(0.05)
    if not ticket.exists():
        lock.unlink(missing_ok=True)
        return None
    found: list[str] = []
    last = time.monotonic()
    try:
        while time.monotonic() - last < quiet:
            for item in root.glob(f"{action}-*.json"):
                try:
                    found += json.loads(item.read_text(encoding="utf-8"))
                    item.unlink()
                    last = time.monotonic()
                except (OSError, ValueError):
                    continue
            try:
                os.utime(lock)
            except OSError:
                pass
            time.sleep(0.05)
    finally:
        lock.unlink(missing_ok=True)
    return sorted(dict.fromkeys(found), key=natural)
