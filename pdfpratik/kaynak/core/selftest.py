"""Paketlenmiş programın eksiksiz olduğunu sınar: PDFPratik.exe --sina sonuc.txt"""
from __future__ import annotations

import tempfile
import traceback
from pathlib import Path


def _checks(folder: Path):
    import pymupdf

    from core import compressor, ocr, security
    from core.config import ICONS_DIR, STYLES_DIR
    from core.editor_engine import TextEdit
    from core.exporter import export
    from core.pdf_document import PdfDocument, load_source, pdf_bytes, write_pdf

    text = "Türkçe ışık ğüşıİöç"

    def files():
        assert (ICONS_DIR / "pdfpratik_logo_horizontal.png").exists() and (STYLES_DIR / "light.qss").exists()
        assert (ocr.TESSDATA / "tur.traineddata").exists()
        from core.config import ASSETS_DIR
        from core.guide import TOPICS
        assert all((ASSETS_DIR / "guide" / f"{t.image}.png").exists() for t in TOPICS if t.image), "kılavuz resimleri eksik"

    def edit():
        blank = pymupdf.open()
        blank.new_page()
        blank.save(folder / "bos.pdf")
        doc = PdfDocument(load_source(folder / "bos.pdf"))
        doc.set_edits(doc.pages[0].uid, [TextEdit(60, 60, text, size=24)])
        write_pdf(doc.pages, doc.base, folder / "a.pdf")
        with pymupdf.open(folder / "a.pdf") as out:
            assert text in out[0].get_text()
        assert (folder / "a.pdf").stat().st_size < 100_000, "yazı tipi küçültülemedi"

    def exports():
        source = load_source(folder / "a.pdf")
        for kind in ("docx", "xlsx", "jpg"):
            export(source.refs(), source, folder / f"a.{kind}", kind, lambda *_: None)
            assert (folder / f"a.{kind}").stat().st_size > 1000

    def scan():
        source = load_source(folder / "a.jpg")
        layer = ocr.recognize(source.refs()[0])
        assert layer and "ışık" in " ".join(w[3] for w in layer.words)

    def protect():
        source = load_source(folder / "a.pdf")
        write_pdf(source.refs(), source, folder / "s.pdf", security.Protection("sifre"))
        assert load_source(folder / "s.pdf", "sifre").encrypted
        assert compressor.compress(pdf_bytes(source.refs(), source), None, False, 50)[0]

    def redact_and_compare():
        from core import comparator, redactor
        source = load_source(folder / "a.pdf")
        found = redactor.scan(source.refs(), source, [], ["Isik", "Işık", "a"])
        if found.matches:
            assert not redactor.apply(found, found.matches).left
        result = comparator.compare(source.refs(), source.refs())
        assert not result.changes

    def network():
        import packaging.version  # noqa: F401
        import requests  # noqa: F401
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        Ed25519PrivateKey.generate()
        from core.support import address, qr_png
        assert qr_png(address()).startswith(b"\x89PNG")
        from core.config import LICENSES_DIR
        assert (LICENSES_DIR / "NOTICE_TR.txt").exists() and (LICENSES_DIR / "LICENSE_AGPL_3.0.txt").exists()

    def windows():
        import sys
        if sys.platform == "win32":
            import pythoncom  # noqa: F401
            import win32com.client  # noqa: F401

    return files, edit, exports, scan, protect, redact_and_compare, network, windows


def run(report: str) -> int:
    lines, failed = [], 0
    with tempfile.TemporaryDirectory(prefix="pdfpratik_", ignore_cleanup_errors=True) as folder:
        for check in _checks(Path(folder)):
            try:
                check()
                lines.append(f"TAMAM  {check.__name__}")
            except Exception:
                failed += 1
                lines.append(f"HATA   {check.__name__}\n{traceback.format_exc()}")
    Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if failed else 0
