"""Word, Excel ve PowerPoint dosyalarını PDF'e çevirir.

Bilgisayardaki Microsoft Office (yoksa LibreOffice) arka planda kullanılır: belgeyi kendi
programı çizdiği için görünüm bozulmaz ve dosya bilgisayardan çıkmaz.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from core.lang import T_

WORD = {".doc", ".docx"}
EXCEL = {".xls", ".xlsx"}
SLIDES = {".ppt", ".pptx"}
TIMEOUT = 180


class OfficeMissing(Exception):
    pass


def to_pdf(path: Path) -> bytes:
    """PDF baytlarını döndürür. Uygun program yoksa OfficeMissing yükselir."""
    with tempfile.TemporaryDirectory(prefix="pdfpratik_", ignore_cleanup_errors=True) as folder:
        target = Path(folder) / "sonuc.pdf"
        if sys.platform == "win32" and _with_microsoft(path.resolve(), target):
            return target.read_bytes()
        office = find_libreoffice()
        if not office:
            raise OfficeMissing
        _with_libreoffice(office, path.resolve(), Path(folder))
        made = next(Path(folder).glob("*.pdf"), None)
        if made is None:
            raise RuntimeError(T_("LibreOffice dosyayı çeviremedi."))
        return made.read_bytes()


def find_libreoffice() -> str | None:
    found = shutil.which("soffice")
    if found:
        return found
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        exe = Path(root) / "LibreOffice/program/soffice.exe" if root else None
        if exe and exe.exists():
            return str(exe)
    return None


def _with_libreoffice(office: str, path: Path, folder: Path) -> None:
    # Ayrı profil: LibreOffice o anda açıksa da çalışır, kullanıcının ayarlarına dokunmaz.
    profile = (folder / "profil").as_uri()
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    subprocess.run([office, f"-env:UserInstallation={profile}", "--headless", "--norestore", "--convert-to",
                    "pdf", "--outdir", str(folder), str(path)], check=True, timeout=TIMEOUT,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)


def _with_microsoft(path: Path, target: Path) -> bool:
    """Office yüklü değilse False. Dosya salt okunur açılır, makroları çalıştırılmaz."""
    import pythoncom
    from win32com.client import DispatchEx

    pythoncom.CoInitialize()
    app = document = None
    kind = path.suffix.lower()
    try:
        name = "Excel" if kind in EXCEL else "PowerPoint" if kind in SLIDES else "Word"
        try:
            app = DispatchEx(f"{name}.Application")
        except pythoncom.com_error:
            return False
        if name != "PowerPoint":  # PowerPoint gizli çalıştırılamaz; belgesi penceresiz açılır
            app.Visible = False
        app.DisplayAlerts = 1 if name == "PowerPoint" else 0  # ikisi de "sorma" demek
        app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        if name == "Excel":
            document = app.Workbooks.Open(str(path), UpdateLinks=0, ReadOnly=True)
            document.ExportAsFixedFormat(0, str(target))
        elif name == "PowerPoint":
            document = app.Presentations.Open(str(path), ReadOnly=True, Untitled=False, WithWindow=False)
            document.SaveAs(str(target), 32)  # ppSaveAsPDF
        else:
            document = app.Documents.Open(str(path), ConfirmConversions=False, ReadOnly=True,
                                          AddToRecentFiles=False, Visible=False)
            document.ExportAsFixedFormat(str(target), 17)
        return target.exists()
    finally:
        try:
            if document is not None:
                document.Close() if kind in SLIDES else document.Close(False)
            # PowerPoint tek kopya çalışır: kullanıcının açık sunusu varsa program kapatılmaz.
            if app is not None and not (kind in SLIDES and app.Presentations.Count):
                app.Quit()
        except pythoncom.com_error:
            pass
        document = app = None
        pythoncom.CoUninitialize()
