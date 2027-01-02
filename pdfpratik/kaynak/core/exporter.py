"""Farklı kaydet: sayfaları Word, Excel, JPG veya PNG olarak yazar."""
from __future__ import annotations

import io
import logging
import re
from copy import deepcopy
from functools import lru_cache, partial
from pathlib import Path
from typing import Callable, Sequence

import pymupdf

from core.pdf_document import (MUPDF_LOCK, PageRef, PdfError, Source, atomic_target,
                               build_pdf_bytes)
from core.lang import T_

FORMATS = {
    "pdf": ("PDF", ".pdf"),
    "docx": ("Word", ".docx"),
    "xlsx": ("Excel", ".xlsx"),
    "jpg": (T_("Resim JPG"), ".jpg"),
    "png": (T_("Resim PNG"), ".png"),
}
EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".jpg": "jpg", ".jpeg": "jpg", ".png": "png"}
IMAGE_DPI = 300
MAX_PIXELS = 100_000_000

Progress = Callable[[int, int], None]


def resolve_target(path, chosen: str) -> tuple[Path, str]:
    """Kaydetme penceresinden gelen ad ile seçilen türü tek bir hedefe çevirir."""
    path = Path(path)
    typed = EXTENSIONS.get(path.suffix.lower())
    if typed == chosen:
        return path, chosen
    if typed and chosen == "pdf":  # tür listesine dokunmadan uzantıyı elle yazmış
        return path, typed
    stem = path.with_suffix("") if typed else path
    return stem.with_name(stem.name + FORMATS[chosen][1]), chosen


def image_targets(path: Path, count: int) -> list[Path]:
    if count == 1:
        return [path]
    digits = max(2, len(str(count)))
    return [path.with_name(f"{path.stem}_{n:0{digits}}{path.suffix}") for n in range(1, count + 1)]


def export(pages: Sequence[PageRef], base: Source, path: Path, fmt: str, progress: Progress, dpi: int = IMAGE_DPI) -> str:
    """Dosyayı yazar; kullanıcıya söylenmesi gereken bir şey varsa metnini döndürür."""
    writer = {"docx": _to_word, "xlsx": _to_excel}.get(fmt) or partial(_to_images, limit=dpi)
    try:
        return writer(build_pdf_bytes(pages, base), Path(path), progress)
    except (PdfError, InterruptedError):
        raise
    except Exception as exc:
        raise PdfError(T_("“{0}” oluşturulamadı: {1}").format(Path(path).name, exc)) from exc


# ----------------------------------------------------------------------- resim

def _to_images(data: bytes, path: Path, progress: Progress, limit: int = IMAGE_DPI) -> str:
    with MUPDF_LOCK:
        doc = pymupdf.open(stream=data, filetype="pdf")
        count = doc.page_count
    try:
        for n, target in enumerate(image_targets(path, count)):
            progress(n, count)
            with atomic_target(target) as tmp, MUPDF_LOCK:
                page = doc[n]
                inches = page.rect.width * page.rect.height / 72 ** 2
                dpi = int(min(limit, (MAX_PIXELS / max(inches, 0.01)) ** 0.5))
                pix = page.get_pixmap(dpi=dpi, alpha=False, colorspace=pymupdf.csRGB)
                if target.suffix.lower() == ".png":
                    pix.save(tmp, output="png")
                else:
                    pix.save(tmp, output="jpeg", jpg_quality=95)
                del pix, page
    finally:
        with MUPDF_LOCK:
            doc.close()
    return ""


# ------------------------------------------------------------------------ Word

def _join_lines(self, delete_end_line_hyphen: bool) -> None:
    """pdf2docx satırları birleştirirken yalnızca İngilizce harflerde boşluk ekler;
    'ışı|ğın' gibi Türkçe harfle biten satırlarda kelimeler yapışırdı."""
    from pdf2docx.text.TextSpan import TextSpan

    def needs_space(c: str) -> bool:
        return bool(c) and not c.isspace() and ord(c[0]) < 0x2E80  # Çince/Japonca hariç

    lines = list(self._instances)
    for line, following in zip(lines, lines[1:]):
        if not line.spans or not following.spans:
            continue
        end, start = line.spans[-1], following.spans[0]
        if not (isinstance(end, TextSpan) and isinstance(start, TextSpan) and end.chars and start.chars):
            continue
        last, first = end.chars[-1], start.chars[0]
        if needs_space(last.c) and last.c != "-" and needs_space(first.c):
            last.c += " "


def _pick_font(name: str, flags: int, text: str, size: float, width: float) -> tuple[str, int]:
    """Bilgisayarda bulunan en yakın yazı tipi ve özgün satır genişliğini tutturan harf ölçeği (%)."""
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF

    installed = _installed_fonts(tuple(QFontDatabase.families()))
    clean = name.split("+")[-1]
    base = re.split(r"[-,]", clean)[0]
    base = re.sub(r"(PSMT|MT|PS)$", "", base)
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base)
    family = next((installed[k] for k in (_key(spaced), _key({"helvetica": "Arial", "times": "Times New Roman",
                   "courier": "Courier New"}.get(_key(base), "-"))) if k in installed), None)
    if family is None:
        wanted = ("Courier New",) if flags & 8 else ("Times New Roman", "Liberation Serif") if flags & 4 \
            else ("Arial", "Liberation Sans")
        family = next((installed[_key(w)] for w in wanted if _key(w) in installed), wanted[0])
    font = QFont(family)
    font.setPixelSize(100)
    font.setBold(bool(flags & 16))
    font.setItalic(bool(flags & 2))
    natural = QFontMetricsF(font).horizontalAdvance(text) * size / 100
    if natural <= 0 or not text.strip():
        return family, 100
    scale = round(100 * width / natural)
    return family, 100 if abs(scale - 100) < 2 else max(70, min(130, scale))


def _key(name: str) -> str:
    return name.lower().replace(" ", "")


@lru_cache(maxsize=2)
def _installed_fonts(families: tuple[str, ...]) -> dict[str, str]:
    return {_key(f): f for f in families}


def _needs_layout(page) -> bool:
    """pdf2docx serbest yerleşimi görünmez tablolarla taklit ediyorsa akıcı Word iyi çıkmaz."""
    if len(page.float_images):
        return True
    return any(len(column.blocks.table_blocks) > len(column.blocks.lattice_table_blocks)
               for section in page.sections for column in section)


def _to_word(data: bytes, path: Path, progress: Progress) -> str:
    from docx import Document
    from pdf2docx import Converter
    from pdf2docx.text.Lines import Lines

    from core import word_layout

    logging.getLogger().setLevel(logging.ERROR)
    Lines.adjust_last_word = _join_lines
    with MUPDF_LOCK:
        converter = Converter(stream=data)
        try:
            settings = converter.default_settings
            converter.load_pages()
            try:
                converter.parse_document(**settings)
                pages = list(converter.pages)
            except InterruptedError:
                raise
            except Exception:
                pages = [None] * converter.fitz_doc.page_count
            document = Document()
            has_text = False
            for n, page in enumerate(pages):
                progress(n, len(pages))
                bare, lines = word_layout.text_free_copy(data, n)
                has_text = has_text or bool(lines)
                try:
                    recognized = any(line["hidden"] for line in lines)  # OCR'lı tarama
                    if page and not recognized and word_layout.ink_ratio(bare) < word_layout.DESIGN_RATIO:
                        body = document.element.body
                        mark, ending = len(body), deepcopy(body[-1])
                        try:
                            page.parse(**settings)
                            if not _needs_layout(page):
                                page.make_docx(document)
                                continue
                        except Exception:  # sade yöntem başaramadı: yarım kalanı silip görünümü koru
                            for extra in list(body)[mark - 1:]:
                                body.remove(extra)
                            body.append(ending)
                    word_layout.add_page(document, bare, lines, _pick_font)
                finally:
                    bare.close()
            with atomic_target(path) as tmp:
                document.save(tmp)
        finally:
            converter.close()
    if not has_text:
        return (T_("Bu PDF taranmış görünüyor: sayfalar Word'e resim olarak eklendi, yazıları düzenlenemez. Düzenlemek için önce üst menüden “Taranmışı Metne Çevir”i çalıştır."))
    return ""


# ----------------------------------------------------------------------- Excel

def _to_excel(data: bytes, path: Path, progress: Progress) -> str:
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    with MUPDF_LOCK:
        doc = pymupdf.open(stream=data, filetype="pdf")
        try:
            sheets = []
            for n, page in enumerate(doc):
                progress(n, doc.page_count)
                sheets.append((n + 1, _page_rows(page) if doc.page_count > 1 else
                               _plumber_table(data) or _page_rows(page)))
        finally:
            doc.close()
    if not any(rows for _, rows in sheets):
        raise PdfError(T_("Bu PDF'te aktarılacak yazı yok; taranmış bir belge olabilir. Önce üst menüden “Taranmışı Metne Çevir”i çalıştır."))
    comma = _uses_decimal_comma(text for _, rows in sheets for cells, _ in rows for text in cells)
    for number, rows in sheets:
        if rows:
            _fill_sheet(book.create_sheet(T_("Sayfa {0}").format(number)), rows, comma)
    with atomic_target(path) as tmp:
        book.save(tmp)
    return ""


def _plumber_table(data: bytes) -> list[tuple[list[str], bool]] | None:
    """Sayfa tek bir tablodan ibaretse (alan seçiminde olduğu gibi) pdfplumber ile okur."""
    try:
        import pdfplumber
        logging.getLogger("pdfminer").setLevel(logging.ERROR)
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            page = pdf.pages[0]
            tables = page.find_tables()
            if len(tables) != 1:
                return None
            x0, top, x1, bottom = tables[0].bbox
            for w in page.extract_words():
                x, y = (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2
                if not (x0 <= x <= x1 and top <= y <= bottom):
                    return None  # tablo dışında yazı var, o da aktarılmalı
            rows = [[" ".join((c or "").split()) for c in row] for row in tables[0].extract()]
    except Exception:
        return None
    return [(row, True) for row in rows] if any(any(r) for r in rows) else None


def _page_rows(page) -> list[tuple[list[str], bool]]:
    """Sayfadaki tabloları ve tablo dışındaki yazıları yukarıdan aşağıya satırlara döker."""
    blocks: list[tuple[float, list[str], bool]] = []
    boxes = []
    for table in page.find_tables().tables:
        box = pymupdf.Rect(table.bbox)
        cells = [[" ".join((c or "").split()) for c in row] for row in table.extract()]
        if not any(any(row) for row in cells):
            continue
        boxes.append(box)
        step = box.height / max(len(cells), 1)
        blocks += [(box.y0 + k * step, row, True) for k, row in enumerate(cells)]
    words = [w for w in page.get_text("words")
             if not any(b.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for b in boxes)]
    blocks += [(y, row, False) for y, row in _text_rows(words)]
    blocks.sort(key=lambda b: b[0])
    return [(row, is_table) for _, row, is_table in blocks]


def _text_rows(words) -> list[tuple[float, list[str]]]:
    lines: list[list] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        middle = (w[1] + w[3]) / 2
        if lines and abs(middle - (lines[-1][0][1] + lines[-1][0][3]) / 2) < 0.5 * (w[3] - w[1]):
            lines[-1].append(w)
        else:
            lines.append([w])
    rows = []
    for line in lines:
        line.sort(key=lambda w: w[0])
        cells: list[list] = []  # x0, x1, metin
        for w in line:
            if cells and w[0] - cells[-1][1] < 1.2 * (w[3] - w[1]):
                cells[-1][1], cells[-1][2] = w[2], f"{cells[-1][2]} {w[4]}"
            else:
                cells.append([w[0], w[2], w[4]])
        rows.append((line[0][1], cells))
    # Çizgisiz tablolar: çok hücreli satırların üst üste binen parçaları aynı sütundur.
    columns: list[list[float]] = []
    for x0, x1 in sorted((c[0], c[1]) for _, cells in rows if len(cells) > 1 for c in cells):
        if columns and x0 <= columns[-1][1]:
            columns[-1][1] = max(columns[-1][1], x1)
        else:
            columns.append([x0, x1])
    result = []
    for y, cells in rows:
        if len(cells) == 1:
            result.append((y, [cells[0][2]]))
            continue
        out = [""] * len(columns)
        for x0, _, text in cells:
            k = max(i for i, c in enumerate(columns) if c[0] <= x0)
            out[k] = f"{out[k]} {text}".strip()
        result.append((y, out))
    return result


_COMMA = re.compile(r"-?(\d{1,3}(\.\d{3})+|\d+),\d+")
_POINT = re.compile(r"-?(\d{1,3}(,\d{3})+|\d+)\.\d+")


def _uses_decimal_comma(texts) -> bool | None:
    """Belge 1.234,56 mı yoksa 1,234.56 mı yazıyor? Emin olunamazsa None."""
    comma = point = 0
    for t in texts:
        if _COMMA.fullmatch(t) and not re.fullmatch(r"-?\d{1,3},\d{3}", t):
            comma += 1
        elif _POINT.fullmatch(t) and not re.fullmatch(r"-?\d{1,3}\.\d{3}", t):
            point += 1
    return None if comma == point else comma > point


def to_number(text: str, comma: bool | None):
    """Yalnızca kesin sayıları çevirir; 00123, tarih, telefon ve TC no metin kalır."""
    if re.fullmatch(r"-?(0|[1-9]\d{0,9})", text):
        return int(text)
    if comma is None or re.match(r"-?0\d", text):
        return None
    group, decimal = (".", ",") if comma else (",", ".")
    g, d = re.escape(group), re.escape(decimal)
    if re.fullmatch(rf"-?(\d{{1,3}}({g}\d{{3}})+({d}\d+)?|\d{{1,12}}{d}\d+)", text):
        plain = text.replace(group, "").replace(decimal, ".")
        return float(plain) if "." in plain else int(plain) if len(plain) < 14 else None
    return None


def _fill_sheet(sheet, rows, comma) -> None:
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    side = Side(style="thin", color="999999")
    border = Border(left=side, right=side, top=side, bottom=side)
    widths: dict[int, int] = {}
    for r, (cells, is_table) in enumerate(rows, 1):
        for c, text in enumerate(cells, 1):
            cell = sheet.cell(r, c)
            if is_table:
                cell.border = border
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            if not text:
                continue
            number = to_number(text, comma)
            if number is None:
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", text)
                cell.data_type = "s"  # “=” ile başlayan yazı formül sayılmasın
            else:
                cell.value = number
                digits = len(re.split(r"[.,]", text)[-1]) if isinstance(number, float) else 0
                grouped = len(re.findall(r"[.,]", text)) > (1 if digits else 0)
                cell.number_format = ("#,##0" if grouped else "0") + ("." + "0" * digits if digits else "")
            if len([t for t in cells if t]) > 1:
                widths[c] = max(widths.get(c, 0), len(text))
    for c, width in widths.items():
        sheet.column_dimensions[get_column_letter(c)].width = min(60, max(9, width + 2))
