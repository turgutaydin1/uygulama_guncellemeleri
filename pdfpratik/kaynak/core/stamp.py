"""Filigran, sayfa numarası, üst ve alt bilgi."""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date
from typing import Optional, Sequence

import pymupdf

from core.arabic import visual
from core.backdrop import FULL, Backdrop, free_share, paint
from core.pdf_document import MUPDF_LOCK, PageRef, PdfError, Source, pdf_bytes
from core.lang import T_

PLACES = (("ust-sol", T_("Üst sol")), ("ust-orta", T_("Üst orta")), ("ust-sag", T_("Üst sağ")),
          ("alt-sol", T_("Alt sol")), ("alt-orta", T_("Alt orta")), ("alt-sag", T_("Alt sağ")))
NUMBERS = ((T_("Sayfa {n} / {toplam}"), T_("Sayfa 1 / 10")), ("{n} / {toplam}", "1 / 10"), (T_("Sayfa {n}"), T_("Sayfa 1")),
           ("{n}", "1"), ("- {n} -", "- 1 -"))
MARGIN = 28.0


@dataclass(frozen=True)
class Stamp:
    text: str = ""                      # filigran yazısı
    image: Optional[bytes] = None       # filigran logosu; verilirse yazının yerine geçer
    scale: int = 60                     # sayfa genişliğinin yüzdesi
    opacity: int = 20                   # yüzde
    angle: int = 45
    color: tuple[float, float, float] = (0.5, 0.5, 0.5)
    behind: bool = False                # yazıların arkasında
    number: str = ""                    # NUMBERS kalıplarından biri
    number_place: str = "alt-orta"
    first_number: int = 1
    lines: tuple[tuple[str, str], ...] = ()  # (yer, yazı): üst ve alt bilgi
    size: float = 10.0
    ink: tuple[float, float, float] = (0.2, 0.2, 0.2)
    pages: Optional[frozenset[int]] = field(default=None)  # None: bütün sayfalar
    back: Optional[Backdrop] = None     # sayfanın arka planı

    @property
    def empty(self) -> bool:
        return not (self.marks or self.back)

    @property
    def marks(self) -> bool:
        """Arka plandan başka eklenecek bir şey var mı?"""
        return bool(self.text.strip() or self.image or self.number or any(t.strip() for _, t in self.lines))

    @property
    def clash(self) -> bool:
        """Sayfa numarası ile üst/alt bilgi aynı yere mi yazılacak?"""
        places = [p for p, t in self.lines if t.strip()] + ([self.number_place] if self.number else [])
        return len(places) != len(set(places))


def _image(stamp: Stamp) -> tuple[bytes, float]:
    """Soldurulmuş ve eğilmiş logo (PNG) ile eğilince ne kadar genişlediği."""
    from PIL import Image

    with Image.open(io.BytesIO(stamp.image)) as im:
        im = im.convert("RGBA")
        im.thumbnail((1600, 1600))
        wide = im.width
        im.putalpha(im.getchannel("A").point(lambda a: a * stamp.opacity // 100))
        turned = im.rotate(stamp.angle, resample=Image.Resampling.BICUBIC, expand=True)
        out = io.BytesIO()
        turned.save(out, "PNG")
        return out.getvalue(), turned.width / wide


def fill_in(text: str, n: int, total: int, name: str) -> str:
    for key, value in (("{n}", str(n)), ("{toplam}", str(total)), ("{tarih}", date.today().strftime("%d.%m.%Y")),
                       ("{dosya}", name)):
        text = text.replace(key, value)
    return text


def stamp_document(doc: pymupdf.Document, stamp: Stamp, name: str = "", offset: int = 0,
                   total: Optional[int] = None, only: Optional[Sequence[int]] = None) -> int:
    """Açık belgeyi damgalar, damgalanan sayfa sayısını döndürür. `offset` tek sayfalık önizlemede sayfanın gerçek yeridir."""
    from core.editor_engine import _Plain, _font, _subset, font_file

    total = total or doc.page_count
    path, bold = font_file("Arial", False, False), font_file("Arial", True, False)
    letters = "".join(visual(fill_in(t, 1, 1, name)) for _, t in stamp.lines) + visual(stamp.number) + name + "0123456789./- "
    small = _subset(path, letters) or _font(path)
    heavy = _subset(bold, stamp.text + visual(stamp.text) + name + "0123456789./- ") or _font(bold)
    logo = _image(stamp) if stamp.image else None
    shared = 0  # logo dosyaya bir kez gömülür
    last, known = stamp.first_number + total - 1, {}
    done = 0
    for i in range(doc.page_count):
        n = i + offset
        if stamp.pages is not None and n not in stamp.pages:
            continue
        done += 1
        size = doc[i].rect
        with _Plain(doc, i) as plain:
            page = plain.page
            if logo:
                w = size.width * stamp.scale / 100 * logo[1]
                with pymupdf.open(stream=logo[0], filetype="png") as shape:
                    ratio = shape[0].rect.height / shape[0].rect.width
                h = w * ratio
                box = plain.rect(((size.width - w) / 2, (size.height - h) / 2, (size.width + w) / 2, (size.height + h) / 2))
                shared = page.insert_image(box, **({"xref": shared} if shared else {"stream": logo[0]}),
                                           rotate=plain.turn, keep_proportion=False, overlay=not stamp.behind)
            elif stamp.text.strip():
                text = visual(fill_in(stamp.text.strip(), n + stamp.first_number, last, name))
                points = size.width * stamp.scale / 100 / max(heavy.text_length(text, 1), 0.01)
                points = min(points, size.height * 0.5)
                length, rise = heavy.text_length(text, points), points * 0.36
                writer = pymupdf.TextWriter(page.rect, opacity=stamp.opacity / 100, color=stamp.color)
                center = plain.point((size.width / 2, size.height / 2))
                writer.append(center + (-length / 2, rise), text, font=heavy, fontsize=points)
                writer.write_text(page, morph=(center, pymupdf.Matrix(plain.turn + stamp.angle)),
                                  overlay=not stamp.behind)
            lines = [(p, visual(fill_in(t.strip(), n + stamp.first_number, last, name))) for p, t in stamp.lines if t.strip()]
            if stamp.number:
                lines.append((stamp.number_place, visual(fill_in(stamp.number, n + stamp.first_number, last, name))))
            for place, text in lines:
                length = small.text_length(text, stamp.size)
                points = stamp.size * min(1.0, (size.width - 2 * MARGIN) / max(length, 1))
                length = small.text_length(text, points)
                x = {"sol": MARGIN, "orta": (size.width - length) / 2, "sag": size.width - MARGIN - length}[place.split("-")[1]]
                y = MARGIN if place.startswith("ust") else size.height - MARGIN + points * 0.7
                writer = pymupdf.TextWriter(page.rect, color=stamp.ink)
                origin = plain.point((x, y))
                writer.append(origin, text, font=small, fontsize=points)
                writer.write_text(page, morph=(origin, pymupdf.Matrix(plain.turn)) if plain.turn else None)
            if stamp.back:  # en son: arkadaki filigranın da altında kalsın
                paint(page, plain.rect((0, 0, size.width, size.height)), (size.width, size.height), plain.turn, stamp.back, known)
    return done


def _look(doc: pymupdf.Document, number: int) -> bytes:
    return doc[number].get_pixmap(dpi=60).samples


def closed_pages(pages: Sequence[PageRef], stamp: Stamp) -> list[int]:
    """Zemini dolu olduğu için (taranmış, boyalı) arka planın görünmeyeceği sayfalar."""
    if not stamp.back:
        return []
    return [n for n, ref in enumerate(pages) if (stamp.pages is None or n in stamp.pages) and free_share(ref) < FULL]


def apply(pages: Sequence[PageRef], base: Source, stamp: Stamp, name: str) -> bytes:
    """Belgenin damgalanmış hali. Dosyanın kendi koruması sürer."""
    data = pdf_bytes(pages, base)
    keep = base.protected and any(p.source is base for p in pages)
    with MUPDF_LOCK:
        doc = pymupdf.open(stream=data, filetype="pdf")
        try:
            if doc.needs_pass and not doc.authenticate(base.password or ""):
                raise PdfError(T_("Belgenin parolası gerekiyor."))
            first = min((n for n in stamp.pages or (0,) if n < doc.page_count), default=0)
            before = _look(doc, first)
            stamp_document(doc, stamp, name)
            if stamp.marks and not stamp.behind and _look(doc, first) == before:  # eklenmediği halde eklendi denmesin
                raise PdfError(T_("Bu belgenin sayfa yapısı eklenen yazıyı göstermiyor. Asıl dosyana dokunulmadı."))
            return doc.tobytes(garbage=2, deflate=True,
                               encryption=pymupdf.PDF_ENCRYPT_KEEP if keep else pymupdf.PDF_ENCRYPT_NONE)
        finally:
            doc.close()


def preview(ref: PageRef, number: int, total: int, stamp: Stamp, name: str, width: int):
    """Tek sayfanın damgalanmış görüntüsü (QImage)."""
    from core.renderer import render

    view, index = ref.view
    with MUPDF_LOCK:
        one = pymupdf.open()
        try:
            one.insert_pdf(view.doc, from_page=index, to_page=index)
            if ref.rotation:
                one[0].set_rotation((one[0].rotation + ref.rotation) % 360)
            stamp_document(one, stamp, name, number, total)
            source = Source(one.tobytes(), name)
        finally:
            one.close()
    return render(source, 0, width)
