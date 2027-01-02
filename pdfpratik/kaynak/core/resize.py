"""Sayfa boylarını eşitleme, belge bilgileri ve içindeki resimleri çıkarma."""
from __future__ import annotations

import hashlib
import io
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Sequence

import pymupdf

from core.pdf_document import MUPDF_LOCK, PageRef, PdfError, Source, pdf_bytes
from core.lang import T_

INFO = (("title", T_("Başlık")), ("author", T_("Yazar")), ("subject", T_("Konu")), ("keywords", T_("Anahtar kelimeler")))


def _open(pages: Sequence[PageRef], base: Source) -> tuple[pymupdf.Document, int]:
    """Belgenin son hali ve kaydederken kullanılacak şifreleme seçeneği (MUPDF_LOCK altında çağrılır)."""
    doc = pymupdf.open(stream=pdf_bytes(pages, base), filetype="pdf")
    if doc.needs_pass and not doc.authenticate(base.password or ""):
        doc.close()
        raise PdfError(T_("Belgenin parolası gerekiyor."))
    keep = base.protected and any(p.source is base for p in pages)
    return doc, pymupdf.PDF_ENCRYPT_KEEP if keep else pymupdf.PDF_ENCRYPT_NONE


@contextmanager
def opened(pages: Sequence[PageRef], base: Source):
    """`_open` gibi; kilit tutulmaz, belgeye dokunan her adım MUPDF_LOCK alır."""
    with MUPDF_LOCK:
        doc, encryption = _open(pages, base)
    try:
        yield doc, encryption
    finally:
        with MUPDF_LOCK:
            doc.close()


def differs(size: tuple[float, float], target: tuple[float, float]) -> bool:
    return abs(size[0] - target[0]) > 1.5 or abs(size[1] - target[1]) > 1.5


def target_for(size: tuple[float, float], paper: tuple[float, float]) -> tuple[float, float]:
    """Yatay sayfa yatay kâğıda, dikey sayfa dikey kâğıda oturur."""
    low, high = sorted(paper)
    return (high, low) if size[0] > size[1] else (low, high)


def equalize(pages: Sequence[PageRef], base: Source, paper: tuple[float, float],
             report: Callable[[int, int], None] = lambda n, total: None) -> bytes:
    """Bütün sayfaları aynı kâğıda, biçimini bozmadan ortalayarak yerleştirir."""
    with MUPDF_LOCK:
        doc, _ = _open(pages, base)
        out = pymupdf.open()
        try:
            changing = [differs(tuple(p.rect)[2:], target_for(tuple(p.rect)[2:], paper)) for p in doc]
            if any(c and (next(p.annots(), None) or next(p.widgets(), None)) for c, p in zip(changing, doc)):
                doc.bake()
            links = []
            for n, page in enumerate(doc):
                report(n, doc.page_count)
                size = page.rect.width, page.rect.height
                if not changing[n]:
                    out.insert_pdf(doc, from_page=n, to_page=n, links=False)
                    links.append((page.get_links(), 1.0, 0.0, 0.0))
                    continue
                w, h = target_for(size, paper)
                k = min(w / size[0], h / size[1])
                dx, dy = (w - size[0] * k) / 2, (h - size[1] * k) / 2
                links.append((page.get_links(), k, dx, dy))
                turn = page.rotation
                page.set_rotation(0)
                new = out.new_page(width=w, height=h)
                new.show_pdf_page(pymupdf.Rect(dx, dy, dx + size[0] * k, dy + size[1] * k), doc, n, rotate=-turn)
                page.set_rotation(turn)
            for page, (found, k, dx, dy) in zip(out, links):
                for item in found:
                    box = item["from"]
                    spot = {"kind": item["kind"], "from": pymupdf.Rect(box.x0 * k + dx, box.y0 * k + dy, box.x1 * k + dx, box.y1 * k + dy)}
                    if item["kind"] == pymupdf.LINK_URI:
                        page.insert_link({**spot, "uri": item["uri"]})
                    elif item["kind"] == pymupdf.LINK_GOTO and 0 <= item["page"] < out.page_count:
                        page.insert_link({**spot, "page": item["page"], "to": pymupdf.Point(0, 0)})
            if doc.get_toc():
                out.set_toc(doc.get_toc())
            out.set_metadata({k: v for k, v in (doc.metadata or {}).items() if k in dict(INFO) and v})
            return out.tobytes(garbage=3, deflate=True)
        finally:
            out.close()
            doc.close()


def with_info(pages: Sequence[PageRef], base: Source, info: dict[str, str]) -> bytes:
    """Başlık, yazar, konu ve anahtar kelimeleri değiştirilmiş belge."""
    with MUPDF_LOCK:
        doc, encryption = _open(pages, base)
        try:
            now = dict(doc.metadata or {})
            doc.del_xml_metadata()  # eski başlık orada kalmasın
            doc.set_metadata({**{k: now.get(k) or "" for k in ("creator", "producer", "creationDate", "modDate")}, **info})
            return doc.tobytes(garbage=2, deflate=True, encryption=encryption)
        finally:
            doc.close()


def pictures(pages: Sequence[PageRef], base: Source, folder: Path, stem: str,
             report: Callable[[int, int], None] = lambda n, total: None) -> list[Path]:
    """Belgenin içindeki resimleri kendi kalitesinde dosyaya yazar. Küçük simgeler ve tekrarlar alınmaz."""
    from PIL import Image

    found, seen = [], set()
    with MUPDF_LOCK:
        doc, _ = _open(pages, base)
        try:
            xrefs = set()
            for n, page in enumerate(doc):
                report(n, doc.page_count)
                for item in page.get_images(full=True):
                    xref, mask, w, h = item[:4]
                    if xref in xrefs or min(w, h) < 40:
                        continue
                    xrefs.add(xref)
                    try:
                        raw = doc.extract_image(xref)
                        data, ext = raw["image"], raw["ext"]
                        if mask:
                            veil = doc.extract_image(mask)["image"]
                            with Image.open(io.BytesIO(data)) as im, Image.open(io.BytesIO(veil)) as alpha:
                                im = im.convert("RGB")
                                im.putalpha(alpha.convert("L").resize(im.size))
                                buf = io.BytesIO()
                                im.save(buf, "PNG")
                                data, ext = buf.getvalue(), "png"
                        elif ext not in ("png", "jpeg", "jpg"):
                            with Image.open(io.BytesIO(data)) as im:
                                buf = io.BytesIO()
                                im.convert("RGB" if im.mode not in ("1", "L", "RGB", "RGBA") else im.mode).save(buf, "PNG")
                                data, ext = buf.getvalue(), "png"
                    except Exception:
                        continue
                    digest = hashlib.sha256(data).digest()
                    if digest not in seen:
                        seen.add(digest)
                        found.append((n + 1, data, "jpg" if ext == "jpeg" else ext))
        finally:
            doc.close()
    out = []
    for k, (number, data, ext) in enumerate(found, 1):
        path = folder / f"{stem}_sayfa{number}_resim{k}.{ext}"
        path.write_bytes(data)
        out.append(path)
    return out
