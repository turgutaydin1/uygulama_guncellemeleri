"""Sayfa içi düzenleme motoru.

Düzenlemeler sayfa başına değişmez bir listedir (`PageRef.edits`). Ekranda gösterilen sayfa da
kaydedilen sayfa da aynı `apply_edits` ile üretilir; ekranda görünen neyse dosyaya o yazılır.

Koordinatlar ("N"): kaynak sayfanın kendi /Rotate açısı uygulanmış, kırpılmamış görünümü;
birim punto, başlangıç sol üst. Yakınlaştırma, kırpma ve Sayfa Masası'ndaki dönüş yalnızca
`Mapper` içinde hesaba katılır.
"""
from __future__ import annotations

import io
import logging
import math
import re
from bisect import bisect_right
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional, Sequence, Union

import pymupdf
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QTransform

from core.arabic import visual
from core.backdrop import mark
from core import forms
from core.pdf_document import MUPDF_LOCK, PageRef, PdfError, Source
from core.lang import T_

Color = tuple[float, float, float]
Point = tuple[float, float]
Box = tuple[float, float, float, float]

NOTE_SIZE = 20.0
FILL_OPACITY = 0.3

# ------------------------------------------------------------------ yazı tipleri

_FONT_DIRS = (Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/liberation"),
              Path("/usr/share/fonts/truetype/dejavu"))
_FONT_FILES = {  # normal, kalın, italik, kalın italik
    "Arial": (("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
              ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf",
               "LiberationSans-Italic.ttf", "LiberationSans-BoldItalic.ttf")),
    "Calibri": (("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),),
    "Segoe UI": (("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),),
    "Tahoma": (("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf"),),
    "Verdana": (("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
                ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf")),
    "Times New Roman": (("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
                        ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf",
                         "LiberationSerif-Italic.ttf", "LiberationSerif-BoldItalic.ttf")),
    "Georgia": (("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),),
    "Courier New": (("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
                    ("LiberationMono-Regular.ttf", "LiberationMono-Bold.ttf",
                     "LiberationMono-Italic.ttf", "LiberationMono-BoldItalic.ttf")),
}


@lru_cache(maxsize=1)
def font_families() -> tuple[str, ...]:
    return tuple(name for name in _FONT_FILES if _find_font(name, 0))


@lru_cache(maxsize=64)
def _find_font(family: str, style: int) -> Optional[str]:
    for names in _FONT_FILES.get(family, ()):
        for folder in _FONT_DIRS:
            if (folder / names[style]).exists():
                return str(folder / names[style])
    return None


def font_file(family: str, bold: bool, italic: bool) -> str:
    style = (1 if bold else 0) + (2 if italic else 0)
    path = _find_font(family, style) or _find_font("Arial", style)
    if not path:
        raise PdfError(T_("Bu bilgisayarda kullanılabilecek bir yazı tipi bulunamadı."))
    return path


@lru_cache(maxsize=32)
def _font(path: str) -> pymupdf.Font:
    with MUPDF_LOCK:
        return pymupdf.Font(fontfile=path)


def closest_family(pdf_font: str, flags: int = 0) -> str:
    name = pdf_font.split("+")[-1].lower().replace(" ", "").replace("-", "")
    for family in font_families():
        if family.lower().replace(" ", "") in name:
            return family
    if flags & 8 or "mono" in name or "courier" in name:
        wanted = "Courier New"
    elif flags & 4 or "times" in name or "serif" in name and "sans" not in name:
        wanted = "Times New Roman"
    else:
        wanted = "Arial"
    return wanted if wanted in font_families() else font_families()[0]


def _subset(path: str, chars: str) -> Optional[pymupdf.Font]:
    """Yalnızca kullanılan harfleri gömer: 1 MB'lık yazı tipi birkaç KB'a iner."""
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont

        logging.getLogger("fontTools").setLevel(logging.ERROR)
        options = subset.Options()
        options.notdef_outline = True
        font = TTFont(path)
        cutter = subset.Subsetter(options)
        cutter.populate(text=chars + " ")
        cutter.subset(font)
        out = io.BytesIO()
        font.save(out)
        return pymupdf.Font(fontbuffer=out.getvalue())
    except Exception:
        return None  # tam yazı tipi gömülür: dosya büyür ama yazı doğru çıkar


class FontBook:
    """Kaydederken belgedeki tüm eklenmiş yazılar için ortak, küçültülmüş yazı tipleri."""

    def __init__(self, pages: Iterable[PageRef]):
        self._chars: dict[str, set[str]] = {}
        self._fonts: dict[str, pymupdf.Font] = {}
        for ref in pages:
            for edit in ref.edits:
                if isinstance(edit, TextEdit):
                    self._chars.setdefault(edit.font_path, set()).update(edit.text, *map(visual, edit.text.split("\n")))
                elif isinstance(edit, OcrEdit):
                    self._chars.setdefault(edit.font_path, set()).update(*(w[3] for w in edit.words))
                elif isinstance(edit, forms.FormEdit):
                    for path in edit.font_paths:
                        self._chars.setdefault(path, set()).update("•?", *edit.texts, *map(visual, edit.texts))

    def get(self, path: str) -> pymupdf.Font:
        if path not in self._fonts:
            self._fonts[path] = _subset(path, "".join(sorted(self._chars.get(path, ())))) or _font(path)
        return self._fonts[path]


# ------------------------------------------------------------------ düzenlemeler

@dataclass(frozen=True)
class TextEdit:
    """Eklenmiş yazı. (x, y) yazının ekrandaki sol üst köşesidir."""
    x: float
    y: float
    text: str
    family: str = "Arial"
    size: float = 14.0
    color: Color = (0.06, 0.09, 0.16)
    bold: bool = False
    italic: bool = False
    align: str = "left"
    width: Optional[float] = None  # None: satırlar kaymaz, kutu yazı kadar genişler
    angle: int = 0                 # eklendiği andaki sayfa dönüşü; yazı ekranda hep düz durur
    leading: float = 1.2

    @property
    def font_path(self) -> str:
        return font_file(self.family, self.bold, self.italic)

    def layout(self) -> tuple[list[tuple[float, float, str]], float, float]:
        """[(sola uzaklık, taban çizgisi, satır)], genişlik, yükseklik"""
        font, size = _font(self.font_path), self.size

        def length(s: str) -> float:
            return font.text_length(s, fontsize=size)

        lines: list[str] = []
        for raw in self.text.replace("\t", "    ").split("\n"):
            if self.width is None:
                lines.append(raw)
                continue
            current = ""
            for word in raw.split(" "):
                trial = f"{current} {word}" if current else word
                if current and length(visual(trial)) > self.width:
                    lines.append(current)
                    current = word
                else:
                    current = trial
            lines.append(current)
        lines = [visual(s) for s in lines]  # Arapça satır bitişik ve sağdan sola yazılsın
        widths = [length(s) for s in lines]
        width = self.width if self.width is not None else max([*widths, size * 0.5])
        factor = {"left": 0.0, "center": 0.5, "right": 1.0}[self.align]
        first = font.ascender * size
        rows = [((width - w) * factor, first + i * size * self.leading, s)
                for i, (s, w) in enumerate(zip(lines, widths))]
        height = (font.ascender - font.descender) * size + (len(lines) - 1) * size * self.leading
        return rows, max(width, *widths), height

    @property
    def baseline(self) -> float:
        return _font(self.font_path).ascender * self.size


@dataclass(frozen=True)
class ImageEdit:
    """İmza veya kaşe. (x, y) resmin ekrandaki sol üst köşesidir."""
    x: float
    y: float
    width: float
    height: float
    data: bytes  # saydam PNG
    angle: int = 0
    behind: bool = False  # sayfanın arka planı: yazıların altında, sayfayı kaplar
    origin: bytes = b""   # arka planın kırpılmamış, soldurulmamış hali
    strength: int = 100   # arka planın koyuluğu, yüzde


@dataclass(frozen=True)
class OcrEdit:
    """Taranmış sayfanın görünmez yazı katmanı."""
    x: float  # ekranda sol üst köşe
    y: float
    angle: int
    words: tuple[tuple[float, float, float, str], ...]  # soldan, taban çizgisi, genişlik, kelime

    @property
    def font_path(self) -> str:
        return font_file("Arial", False, False)


@dataclass(frozen=True)
class RedactEdit:
    """Kalıcı silme. `fill` None ise yalnızca yazı gider, arkasındaki zemin olduğu gibi kalır."""
    boxes: tuple[Box, ...]
    fill: Optional[Color] = None
    patches: tuple[bytes, ...] = ()  # her kutunun yazısız zemini (PNG); desenli zeminde ve taramada
    covers: tuple[Box, ...] = ()  # karartmada `boxes` yalnızca yazıyı, bunlar bütün alanı (resim, çizim) örter


@dataclass(frozen=True)
class MarkupEdit:
    kind: str  # highlight, underline, strikeout, squiggly
    quads: tuple[tuple[Point, Point, Point, Point], ...]  # sol üst, sağ üst, sol alt, sağ alt
    color: Color


@dataclass(frozen=True)
class ShapeEdit:
    kind: str  # rect, ellipse, line, arrow, ink
    points: tuple[Point, ...]
    color: Color
    width: float = 2.0
    fill: Optional[Color] = None


@dataclass(frozen=True)
class NoteEdit:
    x: float
    y: float
    text: str


@dataclass(frozen=True)
class NoteChange:
    """Dosyada önceden bulunan bir notun yeni metni; None ise silinir."""
    index: int
    text: Optional[str]


Edit = Union[TextEdit, ImageEdit, OcrEdit, RedactEdit, MarkupEdit, ShapeEdit, NoteEdit, NoteChange, forms.FormEdit]


def _rotate_back(dx: float, dy: float, angle: int) -> Point:
    """Ekran yönündeki bir uzaklığı, `angle` kadar döndürülmüş sayfanın N yönüne çevirir."""
    return {0: (dx, dy), 90: (dy, -dx), 180: (-dx, -dy), 270: (-dy, dx)}[angle % 360]


def bounds(edit: Edit) -> Optional[QRectF]:
    """Düzenlemenin N koordinatlarındaki çerçevesi."""
    if isinstance(edit, TextEdit):
        _, w, h = edit.layout()
        dx, dy = _rotate_back(w, h, edit.angle)
        return QRectF(QPointF(edit.x, edit.y), QPointF(edit.x + dx, edit.y + dy)).normalized()
    if isinstance(edit, ImageEdit):
        dx, dy = _rotate_back(edit.width, edit.height, edit.angle)
        return QRectF(QPointF(edit.x, edit.y), QPointF(edit.x + dx, edit.y + dy)).normalized()
    if isinstance(edit, ShapeEdit):
        points = edit.points
    elif isinstance(edit, MarkupEdit):
        points = [p for q in edit.quads for p in q]
    elif isinstance(edit, NoteEdit):
        return QRectF(edit.x, edit.y, NOTE_SIZE, NOTE_SIZE)
    else:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def moved(edit: Edit, dx: float, dy: float) -> Edit:
    if isinstance(edit, (TextEdit, NoteEdit, ImageEdit)):
        return replace(edit, x=edit.x + dx, y=edit.y + dy)
    if isinstance(edit, ShapeEdit):
        return replace(edit, points=tuple((x + dx, y + dy) for x, y in edit.points))
    return edit


def resized(edit, new: QRectF):
    if isinstance(edit, ImageEdit):
        x = new.left() if edit.angle in (0, 90) else new.right()
        y = new.top() if edit.angle in (0, 270) else new.bottom()
        w, h = (new.height(), new.width()) if edit.angle % 180 else (new.width(), new.height())
        return replace(edit, x=x, y=y, width=w, height=h)
    old = bounds(edit)
    sx = new.width() / old.width() if old.width() else 1
    sy = new.height() / old.height() if old.height() else 1
    return replace(edit, points=tuple(
        (new.x() + (x - old.x()) * sx, new.y() + (y - old.y()) * sy) for x, y in edit.points))


# ------------------------------------------------------------------ uygulama

def _inherited(doc, xref: int, key: str) -> Optional[str]:
    """Sayfa ağacından miras alınabilen bir değer (MediaBox, CropBox)."""
    for _ in range(50):
        kind, value = doc.xref_get_key(xref, key)
        if kind == "xref":
            return doc.xref_object(int(value.split()[0]))
        if kind != "null":
            return value
        kind, value = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            return None
        xref = int(value.split()[0])
    return None


def _box(doc, xref: int, key: str) -> Optional[pymupdf.Rect]:
    value = _inherited(doc, xref, key)
    try:
        x0, y0, x1, y1 = (float(v) for v in value.strip("[] \n").split())
    except (AttributeError, ValueError):
        return None
    return pymupdf.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


class _Plain:
    """Sayfayı geçici olarak dönüşsüz, kırpılmamış ve (0, 0) başlangıçlı yapar.

    PyMuPDF'in çizim işlevleri döndürülmüş + kırpılmış sayfalarda ve sıfırdan başlamayan
    MediaBox'larda yeri şaşırıyor. Dönüşüm bu yüzden PDF tanımından burada hesaplanır.
    """

    def __init__(self, doc, number: int):
        self.doc, self.number = doc, number

    def __enter__(self) -> "_Plain":
        page = self.doc[self.number]
        self.xref, turn = page.xref, page.rotation
        media = _box(self.doc, self.xref, "MediaBox") or pymupdf.Rect(0, 0, 612, 792)
        crop = _box(self.doc, self.xref, "CropBox")
        seen = (crop & media) if crop else media
        if seen.is_empty:
            seen = media
        self._saved = {k: self.doc.xref_get_key(self.xref, k)[1] for k in ("MediaBox", "CropBox")}
        self._turn = turn
        width, self.height = max(media.x1, 1), max(media.y1, 1)
        self.doc.xref_set_key(self.xref, "MediaBox", f"[0 0 {width:g} {self.height:g}]")
        self.doc.xref_set_key(self.xref, "CropBox", f"[0 0 {width:g} {self.height:g}]")
        self.doc.xref_set_key(self.xref, "Rotate", "0")
        self.page = self.doc.reload_page(page)
        self._close_state()
        x0, y0, x1, y1 = seen
        # N -> PDF kullanıcı koordinatı
        self._pdf = {0: pymupdf.Matrix(1, 0, 0, -1, x0, y1), 90: pymupdf.Matrix(0, 1, 1, 0, x0, y0),
                     180: pymupdf.Matrix(-1, 0, 0, 1, x1, y0), 270: pymupdf.Matrix(0, -1, -1, 0, x1, y1)}[turn]
        self._matrix = self._pdf * pymupdf.Matrix(1, 0, 0, -1, 0, self.height)
        self.turn = turn
        return self

    def _close_state(self) -> None:
        """Sayfanın kendi içeriğini q…Q arasına alır.

        Bazı tarayıcıların PDF'leri ölçek veya kırpma ayarını açık bırakır; sonradan eklenen yazı, imza ve
        filigran o ayarla küçücük kalır veya hiç görünmez.
        """
        if not self.page.get_contents():
            return
        lost, open_ = self.page._count_q_balance()
        pymupdf.TOOLS._insert_contents(self.page, b"q\n" * (lost + 1), False)
        pymupdf.TOOLS._insert_contents(self.page, b"\nQ" * (open_ + 1) + b"\n", True)

    def __exit__(self, *_):
        for key, value in self._saved.items():
            self.doc.xref_set_key(self.xref, key, value)
        self.doc.xref_set_key(self.xref, "Rotate", str(self._turn))
        self.page = self.doc.reload_page(self.page)

    def point(self, p) -> pymupdf.Point:
        return pymupdf.Point(p) * self._matrix

    def rect(self, box) -> pymupdf.Rect:
        rect = pymupdf.Rect(self.point(box[:2]), self.point(box[2:]))
        rect.normalize()
        return rect

    def crop_to(self, box, media: bool = False) -> None:
        a, b = (pymupdf.Point(p) * self._pdf for p in (box[:2], box[2:]))
        value = "[{:.3f} {:.3f} {:.3f} {:.3f}]".format(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))
        self._saved["CropBox"] = value
        if media:
            self._saved["MediaBox"] = value


def _text_annots(page) -> list:
    return [a for a in page.annots() or () if a.type[0] == pymupdf.PDF_ANNOT_TEXT]


def apply_edits(doc, number: int, edits: Iterable[Edit], crop: Optional[Box],
                fonts: Optional[FontBook] = None) -> None:
    with _Plain(doc, number) as plain:
        _apply(plain, list(edits), fonts)
        if crop:
            plain.crop_to(crop)


def _apply(plain: _Plain, edits: list[Edit], fonts: Optional[FontBook]) -> None:
    page = plain.page
    changes = {e.index: e.text for e in edits if isinstance(e, NoteChange)}
    if changes:
        for i, annot in enumerate(_text_annots(page)):
            if i in changes and changes[i] is not None:
                annot.set_info(content=changes[i])
                annot.update()
        doomed = [a.xref for i, a in enumerate(_text_annots(page)) if changes.get(i, "") is None]
        for xref in doomed:
            page.delete_annot(page.load_annot(xref))
    for edit in edits:
        if isinstance(edit, RedactEdit):
            _redact(plain, edit)
        elif isinstance(edit, TextEdit):
            _write_text(plain, edit, fonts)
        elif isinstance(edit, ImageEdit):
            box = bounds(edit)
            turn = (plain.turn + edit.angle) % 360
            xref = page.insert_image(plain.rect(box.getCoords()), stream=edit.data, rotate=turn, keep_proportion=False,
                                     overlay=not edit.behind)
            if edit.behind:
                mark(plain.doc, xref)
        elif isinstance(edit, OcrEdit):
            _write_ocr(plain, edit, fonts)
        elif isinstance(edit, MarkupEdit):
            _markup(plain, edit)
        elif isinstance(edit, ShapeEdit):
            _shape(plain, edit)
        elif isinstance(edit, forms.FormEdit):
            forms.fill(plain.doc, page, edit, fonts.get if fonts else _font)
        elif isinstance(edit, NoteEdit):
            annot = page.add_text_annot(plain.point((edit.x, edit.y)), edit.text, icon="Note")
            annot.set_colors(stroke=(0.98, 0.75, 0.14))
            annot.set_info(title="PDFPratik", content=edit.text)
            annot.update()


def _photos(plain: _Plain) -> set[tuple[int, int]]:
    """Sayfadaki büyük fotoğrafların (JPEG) boyları."""
    return {(i[2], i[3]) for i in plain.page.get_images() if i[8] == "DCTDecode" and i[2] * i[3] > 300_000}


def _keep_photos(plain: _Plain, sizes: set[tuple[int, int]]) -> None:
    """Silme işlemi taranmış sayfanın fotoğrafını sıkıştırmasız bırakır; dosya büyümesin diye yeniden JPEG yapılır."""
    if not sizes:
        return
    for item in plain.page.get_images():
        if (item[2], item[3]) in sizes and item[8] in ("", "FlateDecode") and not item[1]:
            pix = pymupdf.Pixmap(plain.doc, item[0])
            if pix.alpha or pix.n not in (1, 3):
                continue
            plain.doc.update_stream(item[0], pix.tobytes("jpg", jpg_quality=88), compress=False)
            for key, value in (("Filter", "/DCTDecode"), ("ColorSpace", "/DeviceGray" if pix.n == 1 else "/DeviceRGB"),
                               ("BitsPerComponent", "8"), ("DecodeParms", "null"), ("Decode", "null")):
                plain.doc.xref_set_key(item[0], key, value)
            del pix


def _redact(plain: _Plain, edit: RedactEdit) -> None:
    page = plain.page
    for box in edit.boxes:
        page.add_redact_annot(plain.rect(box), fill=edit.fill if edit.fill and not (edit.covers and edit.patches) else False,
                              cross_out=False)
    if edit.covers:
        # Harf kutuları komşu satırlara taşar: yazı ince şeritle, resim ve çizimler tam kutuyla silinir.
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        shown = [(pymupdf.Rect(i["bbox"]), i["width"], i["height"]) for i in page.get_image_info()]
        for box in edit.covers:
            # Üstüne sayfa rengi gelecekse altı boyanmaz; yoksa kenarda ince bir çizgi görünür.
            page.add_redact_annot(plain.rect(box), fill=False if edit.patches else edit.fill, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                              text=pymupdf.PDF_REDACT_TEXT_NONE)
        for k, box in enumerate(edit.covers):
            rect = plain.rect(box)
            # Resmin kenarda kalan pikselleri de silinip beyazlaşır; örtü o kadar taşsın ki ince çizgi görünmesin.
            spill = min(2.0, max((max(r.width / max(w, 1), r.height / max(h, 1)) for r, w, h in shown
                                  if r.intersects(rect)), default=0.0))
            rect += (-spill, -spill, spill, spill)
            if edit.patches:  # siyah yerine sayfa rengi
                page.insert_image(rect, stream=edit.patches[k], rotate=plain.turn, keep_proportion=False)
            elif spill:
                page.draw_rect(rect, color=None, fill=edit.fill)
    elif edit.patches:
        photos = _photos(plain)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        _keep_photos(plain, photos)
        for box, patch in zip(edit.boxes, edit.patches):
            page.insert_image(plain.rect(box), stream=patch, rotate=plain.turn, keep_proportion=False)
    elif edit.fill:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    else:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def _write_text(plain: _Plain, edit: TextEdit, fonts: Optional[FontBook]) -> None:
    page, path = plain.page, edit.font_path
    font = fonts.get(path) if fonts else _font(path)
    rows, _, _ = edit.layout()
    origin = plain.point((edit.x, edit.y))
    writer = pymupdf.TextWriter(page.rect, color=edit.color)
    for dx, baseline, text in rows:
        if text.strip():
            writer.append(origin + (dx, baseline), text, font=font, fontsize=edit.size)
    if not any(text.strip() for _, _, text in rows):
        return
    turn = (plain.turn + edit.angle) % 360
    writer.write_text(page, morph=(origin, pymupdf.Matrix(turn)) if turn else None, overlay=True)


def _write_ocr(plain: _Plain, edit: OcrEdit, fonts: Optional[FontBook]) -> None:
    font = fonts.get(edit.font_path) if fonts else _font(edit.font_path)
    origin = plain.point((edit.x, edit.y))
    writer = pymupdf.TextWriter(plain.page.rect)
    for x, y, width, text in edit.words:
        length = font.text_length(text, fontsize=1)
        if length > 0 and width > 0:
            writer.append(origin + (x, y), text + " ", font=font, fontsize=max(1.0, width / length))
    turn = (plain.turn + edit.angle) % 360
    writer.write_text(plain.page, morph=(origin, pymupdf.Matrix(turn)) if turn else None, render_mode=3)


def _markup(plain: _Plain, edit: MarkupEdit) -> None:
    page = plain.page
    quads = [pymupdf.Quad(*(plain.point(p) for p in quad)) for quad in edit.quads]
    add = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
           "strikeout": page.add_strikeout_annot, "squiggly": page.add_squiggly_annot}[edit.kind]
    annot = add(quads=quads)
    annot.set_colors(stroke=edit.color)
    annot.set_info(title="PDFPratik")
    annot.update()


def arrow_head(start: Point, end: Point, width: float) -> tuple[Point, Point, Point, Point]:
    """Ok ucunun iki köşesi ve gövdenin biteceği nokta: (sol, uç, sağ, gövde sonu)"""
    length = math.dist(start, end)
    size = min(6 + 3.5 * width, max(length, 0.1))
    ux, uy = ((end[0] - start[0]) / length, (end[1] - start[1]) / length) if length else (1.0, 0.0)
    bx, by = end[0] - ux * size, end[1] - uy * size
    half = size * 0.45
    return ((bx - uy * half, by + ux * half), end, (bx + uy * half, by - ux * half), (bx, by))


def _shape(plain: _Plain, edit: ShapeEdit) -> None:
    shape = plain.page.new_shape()
    points = [plain.point(p) for p in edit.points]
    style = {"width": edit.width, "color": edit.color, "lineCap": 1, "lineJoin": 1, "closePath": False}
    if edit.kind in ("rect", "ellipse"):
        rect = pymupdf.Rect(points[0], points[1])
        rect.normalize()
        (shape.draw_rect if edit.kind == "rect" else shape.draw_oval)(rect)
        if edit.fill:
            style |= {"fill": edit.fill, "fill_opacity": FILL_OPACITY}
        style["closePath"] = True
    elif edit.kind == "line":
        shape.draw_line(*points)
    elif edit.kind == "arrow":
        left, tip, right, neck = (plain.point(p) for p in arrow_head(*edit.points, edit.width))
        shape.draw_line(points[0], neck)
        shape.finish(**style)
        shape.draw_polyline([left, tip, right, left])
        style |= {"fill": edit.color, "closePath": True, "width": 0.5}
    elif len(points) < 3:
        shape.draw_line(points[0], points[-1])
    else:
        current = points[0]
        for i in range(1, len(points) - 1):
            control, end = points[i], (points[i] + points[i + 1]) / 2
            shape.draw_bezier(current, current + (control - current) * (2 / 3),
                              end + (control - end) * (2 / 3), end)
            current = end
        shape.draw_line(current, points[-1])
    shape.finish(**style)
    shape.commit(overlay=True)


# ------------------------------------------------------------------ görünen sayfa

_views: OrderedDict = OrderedDict()
_VIEW_LIMIT = 48


def view_of(ref: PageRef) -> tuple[Source, int]:
    """Sayfanın ekranda gösterilecek hali: düzenleme yoksa kaynağın kendisi."""
    if not ref.edits and not ref.crop:
        return ref.source, ref.index
    with MUPDF_LOCK:  # çizim iş parçacığı da buradan geçer
        view = _views.get(ref.look)
        if view is None:
            doc = pymupdf.open()
            try:
                doc.insert_pdf(ref.source.doc, from_page=ref.index, to_page=ref.index)
                apply_edits(doc, 0, ref.edits, ref.crop)
                data = doc.tobytes()
            finally:
                doc.close()
            view = Source(data, ref.source.name)
            _views[ref.look] = view
            while len(_views) > _VIEW_LIMIT:
                _views.popitem(last=False)
        _views.move_to_end(ref.look)
    return view, 0


def region_source(ref: PageRef, box: Box) -> Source:
    """Yalnızca seçili alanı içeren tek sayfalık PDF. Dışarıda kalan içerik gizlenmez, silinir."""
    view, index = view_of(ref)
    ox, oy = ref.crop[:2] if ref.crop else (0, 0)
    x0, y0, x1, y1 = box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy
    with MUPDF_LOCK:
        doc = pymupdf.open()
        try:
            doc.insert_pdf(view.doc, from_page=index, to_page=index)
            w, h = doc[0].rect.width, doc[0].rect.height
            with _Plain(doc, 0) as plain:
                page, keep = plain.page, plain.rect((x0, y0, x1, y1))
                for annot in [a.xref for a in page.annots() or () if not a.rect.intersects(keep)]:
                    page.delete_annot(page.load_annot(annot))
                far = 5000  # kırpılmış sayfanın görünmeyen kenarları da temizlensin
                for outside in ((-far, -far, w + far, y0), (-far, y1, w + far, h + far),
                                (-far, y0, x0, y1), (x1, y0, w + far, y1)):
                    page.add_redact_annot(plain.rect(outside), fill=False, cross_out=False)
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                      graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                      text=pymupdf.PDF_REDACT_TEXT_REMOVE)
                plain.crop_to((x0, y0, x1, y1), media=True)
            page = doc[0]
            page.set_rotation((page.rotation + ref.rotation) % 360)
            return Source(doc.tobytes(garbage=2, deflate=True), ref.source.name)
        finally:
            doc.close()


PATCH_DPI = 200


def _bare_regions(ref: PageRef, boxes: Sequence[Box], margin: float) -> list:
    """Alanların, gerçek yazıları kaldırılmış görüntüleri (numpy RGB) ve her alanın görüntüdeki yeri."""
    import numpy

    view, index = view_of(ref)
    ox, oy = ref.crop[:2] if ref.crop else (0, 0)
    inners = [pymupdf.Rect(b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy) for b in boxes]
    k, found = PATCH_DPI / 72, []
    with MUPDF_LOCK:
        doc = pymupdf.open()
        try:
            doc.insert_pdf(view.doc, from_page=index, to_page=index)
            with _Plain(doc, 0) as plain:
                for inner in inners:
                    plain.page.add_redact_annot(plain.rect(tuple(inner)), fill=False, cross_out=False)
                plain.page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                            text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            page = doc[0]
            clips = [(inner + (-margin, -margin, margin, margin)) & page.rect for inner in inners]
            whole = pymupdf.Rect(clips[0])
            for clip in clips[1:]:
                whole |= clip
            # Sayfa bir kez çizilir, alanlar ondan kesilir: her kelime için yeniden çözmek çok yavaştı
            pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), clip=whole, alpha=False, colorspace=pymupdf.csRGB)
            image = numpy.frombuffer(pix.samples, numpy.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
            image = image.reshape(pix.height, pix.width, 3)
            for clip in clips:
                x0, y0 = max(0, int(clip.x0 * k) - pix.x), max(0, int(clip.y0 * k) - pix.y)
                x1, y1 = -int(-clip.x1 * k // 1) - pix.x, -int(-clip.y1 * k // 1) - pix.y
                found.append((image[y0:max(y1, y0 + 1), x0:max(x1, x0 + 1)].copy(), x0 + pix.x, y0 + pix.y))
            del pix, page
        finally:
            doc.close()
    out = []
    for inner, (image, x0, y0) in zip(inners, found):
        h, w = image.shape[:2]
        left, top = max(0, round(inner.x0 * k) - x0), max(0, round(inner.y0 * k) - y0)
        out.append((image, (left, top, min(w, max(left + 1, round(inner.x1 * k) - x0)),
                            min(h, max(top + 1, round(inner.y1 * k) - y0)))))
    return out


def _bare_region(ref: PageRef, box: Box, margin: float):
    return _bare_regions(ref, [box], margin)[0]


def clean_patches(ref: PageRef, boxes: Sequence[Box]) -> tuple[bytes, ...]:
    return tuple(_cleaned(*region) for region in _bare_regions(ref, boxes, 10))


def clean_patch(ref: PageRef, box: Box) -> bytes:
    return clean_patches(ref, [box])[0]


def _cleaned(image, place) -> bytes:
    """Alanın yazısız zemini: taranmış harfler ve çizgiler, çevrelerindeki dokuyla doldurulur."""
    import cv2
    import numpy

    x0, y0, x1, y1 = place
    size = max(3, min(min(image.shape[:2]) // 2 * 2 - 1, 61))
    paper = cv2.medianBlur(image, size) if size >= 3 else image
    # Medyan, harfin kendisi baskınsa harfin rengine kayar; açık/koyu zemine göre çevreyle dengele.
    ring = numpy.ones(image.shape[:2], bool)
    ring[y0:y1, x0:x1] = False
    if ring.any():
        around = numpy.median(image[ring], axis=0)
        off = numpy.abs(paper.astype(int) - around).max(axis=2) > 90
        paper[off] = around.astype(numpy.uint8)
    ink = (numpy.abs(image.astype(int) - paper).max(axis=2) > 26).astype(numpy.uint8)
    ink[ring] = 0
    ink = cv2.dilate(ink, numpy.ones((5, 5), numpy.uint8))
    clean = cv2.inpaint(cv2.cvtColor(image, cv2.COLOR_RGB2BGR), ink, 5, cv2.INPAINT_TELEA)
    ok, data = cv2.imencode(".png", clean[y0:y1, x0:x1])
    if not ok:
        raise PdfError(T_("Zemin hazırlanamadı."))
    return data.tobytes()


def _plain_surroundings(ref: PageRef, box: Box) -> bool:
    """Alanın çevresi tek renk mi?"""
    import numpy

    image, (x0, y0, x1, y1) = _bare_region(ref, box, 3)
    ring = numpy.ones(image.shape[:2], bool)
    ring[y0:y1, x0:x1] = False
    if not ring.any():
        return True
    edge = image[ring].astype(int)
    common = numpy.median(edge, axis=0)
    return float((numpy.abs(edge - common).max(axis=1) > 10).mean()) < 0.03


def erase_area(ref: PageRef, box: Box) -> RedactEdit:
    """Alanı siler. Düz zeminde her şey gider; desenli zeminde yazı gider, zemin aynen kalır."""
    if _plain_surroundings(ref, box):
        return RedactEdit((box,), sample_background(ref, box))
    return RedactEdit((box,), None, (clean_patch(ref, box),))


def erase_text(ref: PageRef, page: "PageText", a: int, b: int) -> RedactEdit:
    """Seçili harfleri siler; arkasındaki resim, renk ve çizgiler olduğu gibi kalır."""
    lines = page.boxes(a, b)
    if any(line.hidden for line, _ in lines):  # OCR'lı tarama: görünen harfler resmin içinde
        boxes = tuple(r.adjusted(-1.5, -1.5, 1.5, 1.5).getCoords() for _, r in lines)
        return RedactEdit(boxes, None, tuple(clean_patch(ref, box) for box in boxes))
    return RedactEdit(page.erase_boxes(a, b))


def color_patch(ref: PageRef, box: Box) -> bytes:
    """Kutuyu çevresinin rengiyle dolduran resim (PNG).

    Kutunun içinden hiç örnek alınmaz; bu yüzden silinen yazının gölgesi veya izi sonuca geçemez.
    """
    import numpy

    view, index = view_of(ref)
    ox, oy = ref.crop[:2] if ref.crop else (0, 0)
    zoom = 2
    with MUPDF_LOCK:
        page = view.doc[index]
        inner = pymupdf.Rect(box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy) & page.rect
        reach = max(6, min(inner.width, inner.height))  # yazının çevresine taşan gölgeden de uzağa bak
        around = (inner + (-reach, -reach, reach, reach)) & page.rect
        pix = page.get_pixmap(clip=around, matrix=pymupdf.Matrix(zoom, zoom), alpha=False, colorspace=pymupdf.csRGB,
                              annots=False)
        shot = numpy.frombuffer(pix.samples, numpy.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
        shot = shot.reshape(pix.height, pix.width, 3).astype(numpy.float32)
        x0, y0 = (max(0, round(v * zoom) - o) for v, o in ((inner.x0, pix.x), (inner.y0, pix.y)))
        x1, y1 = (round(v * zoom) - o for v, o in ((inner.x1, pix.x), (inner.y1, pix.y)))
        del pix, page
    upright = y1 - y0 > x1 - x0  # dikey duran yazıda sağ ve sol kenara bakılır
    if upright:
        shot, x0, y0, x1, y1 = shot.transpose(1, 0, 2), y0, x0, y1, x1
    width, height = max(1, x1 - x0), max(1, y1 - y0)
    first = min(x0, shot.shape[1] - 1)

    def common(colors):  # en yaygın renk: araya giren harf, çizgi ve gölgeler azınlıkta kalır
        codes = (colors // 12).astype(numpy.int64) @ numpy.array([4096, 64, 1])
        values, counts = numpy.unique(codes, return_counts=True)
        return colors[codes == values[counts.argmax()]].mean(axis=0)

    def edge(strip):
        if not strip.size:
            return None
        step = max(1, width // 12)
        spots = list(range(0, width, step))
        found = numpy.array([common(strip[:, max(0, first + x - 2 * step - 12):first + x + 2 * step + 13].reshape(-1, 3))
                             for x in spots])
        return numpy.stack([numpy.interp(range(width), spots, found[:, c]) for c in range(3)], axis=1)
    top, bottom = edge(shot[:max(0, y0 - 1)]), edge(shot[y1 + 1:])
    if top is None and bottom is None:
        sides = numpy.concatenate([shot[:, :x0].reshape(-1, 3), shot[:, x1:].reshape(-1, 3)])
        top = numpy.tile(common(sides) if len(sides) else [255.0] * 3, (width, 1))
    top, bottom = (top if top is not None else bottom), (bottom if bottom is not None else top)
    k = numpy.linspace(0, 1, height)[:, None, None]
    fill = (top[None] * (1 - k) + bottom[None] * k).round().clip(0, 255).astype(numpy.uint8)
    if upright:
        fill = fill.transpose(1, 0, 2)
    height, width = fill.shape[:2]
    return pymupdf.Pixmap(pymupdf.csRGB, width, height, numpy.ascontiguousarray(fill).tobytes(), 0).tobytes("png")


def sample_background(ref: PageRef, box: Box) -> Color:
    """Silinecek alanın hemen çevresindeki en yaygın renk."""
    view, index = view_of(ref)
    ox, oy = ref.crop[:2] if ref.crop else (0, 0)
    with MUPDF_LOCK:
        page = view.doc[index]
        inner = pymupdf.Rect(box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy)
        outer = (inner + (-3, -3, 3, 3)) & page.rect
        if outer.is_empty:
            return 1.0, 1.0, 1.0
        pix = page.get_pixmap(clip=outer, alpha=False, colorspace=pymupdf.csRGB, annots=False)
        colors: Counter = Counter()
        for y in range(pix.height):
            for x in range(pix.width):
                if not inner.contains(pymupdf.Point(pix.x + x + 0.5, pix.y + y + 0.5)):
                    colors[pix.pixel(x, y)] += 1
        del pix, page
    if not colors:
        return 1.0, 1.0, 1.0
    r, g, b = colors.most_common(1)[0][0]
    return r / 255, g / 255, b / 255


# ------------------------------------------------------------------ notlar

@dataclass(frozen=True)
class NoteInfo:
    box: QRectF               # N
    text: str
    edit: Optional[int]       # ref.edits içindeki sıra; None ise dosyada önceden vardı
    existing: Optional[int]


def notes_of(ref: PageRef) -> list[NoteInfo]:
    view, index = view_of(ref)
    ox, oy = ref.crop[:2] if ref.crop else (0, 0)
    deleted = {e.index for e in ref.edits if isinstance(e, NoteChange) and e.text is None}
    mine = [i for i, e in enumerate(ref.edits) if isinstance(e, NoteEdit)]
    with MUPDF_LOCK:
        page = view.doc[index]
        found = []
        for annot in _text_annots(page):
            r = annot.rect * page.rotation_matrix
            r.normalize()
            found.append((QRectF(r.x0 + ox, r.y0 + oy, r.width, r.height), annot.info.get("content", "")))
        del page
    before = len(found) - len(mine)
    originals = [i for i in range(before + len(deleted)) if i not in deleted]
    result = []
    for k, (box, text) in enumerate(found):
        if k < before:
            result.append(NoteInfo(box, text, None, originals[k]))
        else:
            result.append(NoteInfo(box, text, mine[k - before], None))
    return result


# ------------------------------------------------------------------ yazı seçimi

@dataclass(frozen=True)
class Char:
    c: str
    box: QRectF  # N
    line: int


@dataclass(frozen=True)
class Line:
    first: int
    last: int
    direction: Point
    font: str
    flags: int
    size: float
    color: Color
    origin: Point  # taban çizgisinin başı, N
    hidden: bool = False  # görünmez OCR yazısı
    runs: tuple = ()      # satırda birden çok biçim varsa her birinin Line'ı


_ITEM = re.compile(r"\s*(?:[•▪●○◦■□–—*]\s|-\s|\d{1,3}(?:\.\d{1,3})+[.)]?\s|(?:\d{1,3}|[a-zçğıöşü]|[ivxIVX]{1,4})[.)]\s|\(?(?:\d{1,3}|[a-zçğıöşü])\)\s|MADDE\b)")


class PageText:
    """Sayfadaki harfler, okuma sırasıyla."""

    def __init__(self, ref: PageRef):
        self.chars: list[Char] = []
        self.lines: list[Line] = []
        view, index = view_of(ref)
        ox, oy = ref.crop[:2] if ref.crop else (0, 0)
        with MUPDF_LOCK:
            page = view.doc[index]
            matrix = page.rotation_matrix
            spin = page.rotation
            raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
            del page
        for block in raw["blocks"]:
            for line in block.get("lines", ()):
                first = len(self.chars)
                span = max(line["spans"], key=lambda s: len(s["chars"]), default=None)
                for s in line["spans"]:
                    for ch in s["chars"]:
                        r = pymupdf.Rect(ch["bbox"]) * matrix
                        r.normalize()
                        self.chars.append(Char(ch["c"], QRectF(r.x0 + ox, r.y0 + oy, r.width, r.height),
                                               len(self.lines)))
                if len(self.chars) == first:
                    continue
                dx, dy = line["dir"]
                for _ in range(spin // 90):
                    dx, dy = -dy, dx
                start = pymupdf.Point(line["spans"][0]["chars"][0]["origin"]
                                      if line["spans"][0]["chars"] else span["origin"]) * matrix
                rgb = span["color"]
                self.lines.append(Line(
                    first, len(self.chars) - 1, (round(dx), round(dy)), span["font"], span["flags"],
                    span["size"], ((rgb >> 16) / 255, (rgb >> 8 & 255) / 255, (rgb & 255) / 255),
                    (start.x + ox, start.y + oy), span.get("alpha", 255) == 0,
                    self._runs(line["spans"], first, matrix, ox, oy)))
        self._starts = [line.first for line in self.lines]

    @staticmethod
    def _runs(spans, first: int, matrix, ox: float, oy: float) -> tuple[Line, ...]:
        if len({(s["font"], round(s["size"], 1), s["color"]) for s in spans if any(c["c"].strip() for c in s["chars"])}) < 2:
            return ()
        out = []
        for s in spans:
            if s["chars"]:
                at, rgb = pymupdf.Point(s["chars"][0]["origin"]) * matrix, s["color"]
                out.append(Line(first, first + len(s["chars"]) - 1, (1, 0), s["font"], s["flags"], s["size"],
                                ((rgb >> 16) / 255, (rgb >> 8 & 255) / 255, (rgb & 255) / 255), (at.x + ox, at.y + oy)))
                first += len(s["chars"])
        return tuple(out)

    def char_at(self, x: float, y: float, reach: float = 0.0) -> int:
        """Noktanın üstündeki harf; `reach` verilirse o uzaklığa kadar en yakını, yoksa -1."""
        best, distance = -1, reach
        for i, ch in enumerate(self.chars):
            b = ch.box
            dx = max(b.left() - x, 0, x - b.right())
            dy = max(b.top() - y, 0, y - b.bottom())
            d = math.hypot(dx, dy * 2)  # aynı satırdaki harf, üst satırdakine yeğlenir
            if d == 0:
                return i
            if d < distance:
                best, distance = i, d
        return best

    def line_of(self, index: int) -> Line:
        return self.lines[bisect_right(self._starts, index) - 1]

    def word_at(self, index: int) -> tuple[int, int]:
        line = self.line_of(index)
        a = b = index
        while a > line.first and not self.chars[a - 1].c.isspace():
            a -= 1
        while b < line.last and not self.chars[b + 1].c.isspace():
            b += 1
        return a, b

    def _pieces(self, a: int, b: int) -> list[tuple[Line, int, int]]:
        a, b = min(a, b), max(a, b)
        return [(ln, max(a, ln.first), min(b, ln.last)) for ln in self.lines if ln.last >= a and ln.first <= b]

    def text(self, a: int, b: int) -> str:
        return "\n".join("".join(self.chars[i].c for i in range(s, e + 1)).rstrip()
                         for _, s, e in self._pieces(a, b))

    def flowing(self, a: int = 0, b: int | None = None) -> str:
        """Kopyalanacak yazı: paragrafın satırları birleşir, başka programda bozuk satırlar kalmaz.

        Başlıklar, maddeler, tablolar ve kısa satırlar ayrı kalır; sütunların arasına sekme konur.
        """
        if not self.chars:
            return ""
        rows: list[list] = []  # [yazı, çerçeve, punto, tam satırın çerçevesi]
        for line, s, e in self._pieces(a, len(self.chars) - 1 if b is None else b):
            words = "".join(self.chars[i].c for i in range(s, e + 1)).replace("\u00a0", " ").strip()
            if not words:
                continue
            box, flat = self._line_box(line), line.direction == (1, 0)
            last = rows[-1] if rows else None
            if last and flat and last[3] and abs(last[1].center().y() - box.center().y()) \
                    < min(last[1].height(), box.height()) * 0.5 and box.left() > last[1].left():
                # Taranmış belgelerde her kelime ayrı parça olabilir.
                gap = box.left() - last[1].right()
                last[0] += ("\t" if gap > box.height() * 1.8 else " " if gap > box.height() * 0.05 else "") + words
                last[1] = last[1].united(box)
            else:
                rows.append([words, box, line.size, flat])
        out = ""
        for n, (words, box, size, flat) in enumerate(rows):
            if n:
                joint = self._joint(rows[n - 1], rows[n], rows)
                if joint == " " and out.endswith("\xad"):  # heceden bölünmüş kelime
                    out, joint = out[:-1], ""
                elif joint == " " and out.endswith("-") and words[0].islower():
                    joint = ""
                out += joint
            out += words
        return out.replace("\xad", "").strip()

    def _line_box(self, line: Line) -> QRectF:
        box = None
        for i in range(line.first, line.last + 1):
            if not self.chars[i].c.isspace():
                box = box.united(self.chars[i].box) if box else QRectF(self.chars[i].box)
        return box or QRectF(self.chars[line.first].box)

    @staticmethod
    def _joint(before: list, now: list, rows: list) -> str:
        """İki satırın arası: aynı paragrafsa boşluk, yeni paragrafsa boş satır, yoksa satır başı."""
        if not (before[3] and now[3]):
            return "\n"
        r0, r1 = before[1], now[1]
        high = max(min(r0.height(), r1.height()), 1.0)
        step = r1.center().y() - r0.center().y()
        if step < 0 or step > high * 2.1:
            return "\n\n"
        if "\t" in before[0] or "\t" in now[0] or _ITEM.match(now[0]):
            return "\n"
        margin = max(r[1].right() for r in rows if abs(r[1].left() - r0.left()) < high * 4)
        wide = margin - r0.left() > high * 14  # dar sütunlarda (adres, tablo) satırlar ayrı kalır
        same = abs(before[2] - now[2]) <= max(before[2], now[2]) * 0.2
        indent = r1.left() - r0.left()
        full = margin - r0.right() < high * 2.5
        return " " if wide and same and full and -high * 4 < indent < high * 1.2 else "\n"

    def boxes(self, a: int, b: int) -> list[tuple[Line, QRectF]]:
        out = []
        for line, s, e in self._pieces(a, b):
            while e > s and self.chars[e].c.isspace():
                e -= 1
            box = QRectF(self.chars[s].box)
            for i in range(s + 1, e + 1):
                box = box.united(self.chars[i].box)
            out.append((line, box))
        return out

    def quads(self, a: int, b: int) -> tuple:
        return tuple(_quad(line.direction, r) for line, r in self.boxes(a, b))

    def erase_boxes(self, a: int, b: int) -> tuple[Box, ...]:
        """MuPDF kutuya değen her harfi siler; komşu satırlar gitmesin diye ince bir şerit verilir."""
        out = []
        for line, r in self.boxes(a, b):
            if line.direction[0]:
                pad = r.height() * 0.4
                cut = min(0.4, r.width() * 0.2)
                out.append((r.left() + cut, r.top() + pad, r.right() - cut, r.bottom() - pad))
            else:
                pad = r.width() * 0.4
                cut = min(0.4, r.height() * 0.2)
                out.append((r.left() + pad, r.top() + cut, r.right() - pad, r.bottom() - cut))
        return tuple(out)


def _quad(direction: Point, r: QRectF):
    x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
    if direction == (0, -1):
        return (x0, y1), (x0, y0), (x1, y1), (x1, y0)
    if direction == (0, 1):
        return (x1, y0), (x1, y1), (x0, y0), (x0, y1)
    if direction == (-1, 0):
        return (x1, y1), (x0, y1), (x1, y0), (x0, y0)
    return (x0, y0), (x1, y0), (x0, y1), (x1, y1)


# ------------------------------------------------------------------ koordinat dönüşümü

class Mapper:
    """N ile sayfanın ekrandaki (döndürülmüş, kırpılmış, `scale` kat büyütülmüş) hali arasında."""

    def __init__(self, ref: PageRef, scale: float, left: float = 0.0, top: float = 0.0):
        w, h = ref.base_size
        cx, cy = ref.crop[:2] if ref.crop else (0.0, 0.0)
        turn = {0: QTransform(1, 0, 0, 1, 0, 0), 90: QTransform(0, 1, -1, 0, h, 0),
                180: QTransform(-1, 0, 0, -1, w, h), 270: QTransform(0, -1, 1, 0, 0, w)}[ref.rotation]
        self.forward = QTransform.fromTranslate(-cx, -cy) * turn * QTransform.fromScale(scale, scale) \
            * QTransform.fromTranslate(left, top)
        self.backward = self.forward.inverted()[0]

    def to_screen(self, item):
        return self._map(self.forward, item)

    def to_page(self, item):
        return self._map(self.backward, item)

    @staticmethod
    def _map(matrix: QTransform, item):
        return matrix.mapRect(item) if isinstance(item, QRectF) else matrix.map(QPointF(item))
