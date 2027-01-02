"""assets/licenses/THIRD_PARTY_LICENSES.txt dosyasını kurulu paketlerin kendi lisans metinlerinden üretir."""
import importlib.metadata as meta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "assets" / "licenses" / "THIRD_PARTY_LICENSES.txt"
PACKAGES = (("PySide6_Essentials", "LGPL-3.0", "The Qt Company Ltd. ve katkıda bulunanlar"),
            ("shiboken6", "LGPL-3.0", "The Qt Company Ltd. ve katkıda bulunanlar"),
            ("PyMuPDF", "AGPL-3.0", "Artifex Software, Inc."),
            *((n, "", "") for n in ("numpy", "opencv-python-headless", "pillow", "pdf2docx", "python-docx", "lxml", "fonttools",
                                    "pdfplumber", "pdfminer.six", "pypdfium2", "openpyxl", "et_xmlfile", "requests", "urllib3",
                                    "idna", "certifi", "charset-normalizer", "packaging", "cryptography", "cffi", "pycparser",
                                    "typing_extensions", "fire", "termcolor", "qrcode")))
WORDS = ("licen", "copying", "notice")
INTRO = """PDFPratik'in kullandığı açık kaynak yazılımlar

PySide6 / Qt for Python (LGPL-3.0)
© The Qt Company Ltd. ve katkıda bulunanlar. Qt kütüphaneleri değiştirilmeden kullanılır ve programa ayrı dosyalar (.dll) olarak eklenir. _internal klasöründeki bu dosyaları kendi derlediğin uyumlu sürümle değiştirebilirsin. Kaynak kodu: https://download.qt.io/official_releases/QtForPython/

PyMuPDF ve MuPDF (AGPL-3.0)
© Artifex Software, Inc. PDFPratik bu yüzden AGPL-3.0 ile dağıtılır ve kaynak kodu açıktır.
Kaynak kodu: https://github.com/pymupdf/PyMuPDF

Python (PSF-2.0), © Python Software Foundation.
PyInstaller başlatıcısı (GPL-2.0, dağıtılan programlar için özel istisnayla), © PyInstaller Development Team.
Tesseract Türkçe dil verisi (Apache-2.0), © Google Inc. ve Tesseract katkıcıları.
Windows sürümünde pywin32 (PSF-2.0), © Mark Hammond ve katkıda bulunanlar.

AGPL-3.0, LGPL-3.0 ve GPL-3.0 metinlerinin tamamı üstteki düğmelerdedir. Ötekiler aşağıdadır.
"""


def main():
    parts = [INTRO]
    for name, license_, owner in PACKAGES:
        d = meta.distribution(name)
        kind = license_ or d.metadata.get("License-Expression") or (d.metadata.get("License") or "").split("\n")[0][:80] or "MIT"
        parts.append(f"{'=' * 50}\n{d.metadata['Name']} {d.version}  •  {kind}" + (f"\n© {owner}" if owner else "") + "\n" + "=" * 50)
        if license_:
            continue
        seen = set()
        for f in d.files or ():
            low = str(f).lower()
            if any(w in f.name.lower() or "/licenses/" in low for w in WORDS) and not low.endswith((".py", ".pyc", ".json")):
                text = f.locate().read_text(encoding="utf-8", errors="replace").strip()
                if text and text not in seen:
                    seen.add(text)
                    parts.append(text)
        assert seen, name
    OUT.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    print(OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
