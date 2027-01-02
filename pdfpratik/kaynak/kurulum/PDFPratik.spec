# PyInstaller tarifi: cikti/PDFPratik klasörü. Kurulum programı da taşınabilir paket de bundan yapılır.
# Tek dosyalık exe bilerek yapılmaz: Qt dosyaları (LGPL) ayrı ve değiştirilebilir kalır, program da hızlı açılır.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent
ICON = str(ROOT / "assets/icons/pdfpratik_icon.ico")
sys.path.insert(0, str(ROOT))
from core.version import APP_NAME, APP_VERSION, BUILD_DATE, DEVELOPER_NAME  # noqa: E402

info = None
if sys.platform == "win32":  # dosyanın Özellikler > Ayrıntılar bölümü
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                     VarStruct, VSVersionInfo)
    number = tuple(([int(n) for n in APP_VERSION.split(".")] + [0] * 4)[:4])
    info = VSVersionInfo(ffi=FixedFileInfo(filevers=number, prodvers=number), kids=[
        StringFileInfo([StringTable("041F04B0", [StringStruct(k, v) for k, v in (
            ("CompanyName", DEVELOPER_NAME), ("FileDescription", APP_NAME), ("FileVersion", APP_VERSION),
            ("InternalName", APP_NAME), ("LegalCopyright", f"© {BUILD_DATE[:4]} {DEVELOPER_NAME}"),
            ("OriginalFilename", "PDFPratik.exe"), ("ProductName", APP_NAME), ("ProductVersion", APP_VERSION))])]),
        VarFileInfo([VarStruct("Translation", [0x041F, 1200])])])

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "assets"), "assets"), *collect_data_files("docx"), *collect_data_files("pdfminer")],
    hiddenimports=["win32timezone"] if sys.platform == "win32" else [],
    excludes=["tkinter", "matplotlib", "pytest", "IPython", "onnxruntime", "networkx", "pymupdf4llm",
              "pymupdf.layout", "numba", "llvmlite", "scipy", "pandas",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtMultimedia"],
)
a.datas = [d for d in a.datas if not d[0].replace("\\", "/").startswith("pymupdf/layout/")]  # kullanılmayan 50 MB
# python-docx çalışırken yalnızca default.docx'i kullanır; açılmış şablon klasörü gereksiz ve
# '[Content_Types].xml' adı MSIX'te rezerve olduğundan Mağaza paketini bozar.
a.datas = [d for d in a.datas if "docx/templates/default-docx-template" not in d[0].replace("\\", "/")]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="PDFPratik", icon=ICON, console=False, upx=False, version=info)
COLLECT(exe, a.binaries, a.datas, name="PDFPratik", upx=False)
