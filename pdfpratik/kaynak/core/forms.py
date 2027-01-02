"""PDF formu doldurma: alanları okur, yazılan değeri ve görüntüsünü dosyaya işler.

Görüntüyü biz çizeriz: formun kendi yazı tipinde ğ, ş, ı gibi harfler çoğu zaman bulunmaz.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable, Optional, Sequence
from weakref import WeakKeyDictionary

import pymupdf

from core.arabic import visual
from core.pdf_document import MUPDF_LOCK, PageRef, Source

READ_ONLY, MULTILINE, PASSWORD, EDITABLE, COMB = 1, 1 << 12, 1 << 13, 1 << 18, 1 << 24
STYLE_KEY = "PDFPratikStyle"
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class FieldStyle:
    """Bir kutudaki yazının görünüşü. Boy en büyük boydur: sığmayan yazı kendiliğinden küçülür."""
    family: str = "Arial"
    size: float = 0.0   # 0: kutuya göre
    bold: bool = False
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def font_path(self) -> str:
        from core.editor_engine import font_file
        return font_file(self.family, self.bold, False)


@dataclass(frozen=True)
class Field:
    index: int          # sayfadaki sırası
    name: str
    kind: str           # text, check, radio, combo, list
    box: Box            # N koordinatları
    value: str          # yazı; işaretli kutuda "1", boşta ""
    choices: tuple[tuple[str, str], ...] = ()  # (dosyadaki değer, görünen yazı)
    flags: int = 0
    limit: int = 0
    size: float = 0.0   # 0: kutuya göre
    style: FieldStyle = FieldStyle()

    @property
    def styled(self) -> bool:
        """Yazı tipi, boyu ve rengi değiştirilebilen kutu."""
        return self.kind in ("text", "combo")

    @property
    def wraps(self) -> bool:
        """Uzun yazı alt satıra geçebilir: harfleri ayrı kutucuklara yazılan alan ve şifre dışında hepsi."""
        return self.kind == "text" and not self.flags & (PASSWORD | COMB)

    @property
    def multiline(self) -> bool:
        return self.kind == "text" and bool(self.flags & MULTILINE)

    @property
    def secret(self) -> bool:
        return self.kind == "text" and bool(self.flags & PASSWORD)

    @property
    def editable(self) -> bool:
        return self.kind == "combo" and bool(self.flags & EDITABLE)

    def shown(self, value: str) -> str:
        return next((text for key, text in self.choices if key == value), value)


@dataclass(frozen=True)
class FormEdit:
    """Bir sayfanın doldurulmuş alanları: (sıra, değer)."""
    values: tuple[tuple[int, str], ...]
    texts: tuple[str, ...] = ()  # görünecek yazılar; yazı tipi küçültülürken gerekli harfler
    styles: tuple[tuple[int, FieldStyle], ...] = ()  # kullanıcının değiştirdiği görünüşler

    @property
    def font_paths(self) -> set[str]:
        return {FieldStyle().font_path, *(s.font_path for _, s in self.styles)}


_KINDS = {pymupdf.PDF_WIDGET_TYPE_TEXT: "text", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "check",
          pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio", pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "combo",
          pymupdf.PDF_WIDGET_TYPE_LISTBOX: "list"}
_cache: "WeakKeyDictionary[Source, dict[int, tuple[Field, ...]]]" = WeakKeyDictionary()


def has_form(source: Source) -> bool:
    with MUPDF_LOCK:
        return bool(source.doc.is_form_pdf)


def fields_of(source: Source, index: int) -> tuple[Field, ...]:
    """Sayfanın doldurulabilir alanları."""
    pages = _cache.setdefault(source, {})
    if index not in pages:
        with MUPDF_LOCK:
            found = []
            if source.doc.is_form_pdf:
                page = source.doc[index]
                for n, w in enumerate(page.widgets()):
                    field = _read(source.doc, page, n, w)
                    if field:
                        found.append(field)
        pages[index] = tuple(found)
    return pages[index]


def _read(doc, page, n: int, w) -> Optional[Field]:
    kind = _KINDS.get(w.field_type)
    hidden = _number(doc, w.xref, "F") & (2 | 32)
    if kind is None or w.field_flags & READ_ONLY or hidden or w.rect.is_empty:
        return None
    if kind in ("check", "radio"):
        value = "1" if doc.xref_get_key(w.xref, "AS")[1].lstrip("/") not in ("Off", "null", "") else ""
    else:
        value = w.field_value if isinstance(w.field_value, str) else ""
    choices = tuple((c, c) if isinstance(c, str) else (str(c[0]), str(c[1])) for c in w.choice_values or ())
    box = tuple(w.rect * page.rotation_matrix)
    box = (min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3]))
    return Field(n, w.field_name or "", kind, box, value, choices, w.field_flags, int(w.text_maxlen or 0),
                 float(w.text_fontsize or 0), _read_style(doc, w))


def _read_style(doc, w) -> FieldStyle:
    """Dosyadaki görünüş. Yazı tipini daha önce biz seçtiysek kutunun yanına yazmışızdır."""
    c = tuple(float(v) for v in w.text_color or (0,))
    color = c if len(c) == 3 else c * 3 if len(c) == 1 else tuple((1 - v) * (1 - c[3]) for v in c[:3]) if len(c) == 4 else (0.0,) * 3
    kept = re.fullmatch(r"(.+)\|([01])", doc.xref_get_key(w.xref, STYLE_KEY)[1] or "")
    return FieldStyle(kept[1] if kept else "Arial", float(w.text_fontsize or 0), bool(kept and kept[2] == "1"), color)


def values_of(ref: PageRef) -> dict[int, str]:
    """Alanların şu anki değerleri: dosyadakiler, üstüne doldurulanlar."""
    now = {f.index: f.value for f in fields_of(ref.source, ref.index)}
    for edit in ref.edits:
        if isinstance(edit, FormEdit):
            now.update(edit.values)
    return now


def style_of(ref: PageRef, field: Field) -> FieldStyle:
    return next((dict(e.styles)[field.index] for e in ref.edits
                 if isinstance(e, FormEdit) and field.index in dict(e.styles)), field.style)


def _filled(page: PageRef, values: dict[int, str], styles: dict[int, FieldStyle]) -> tuple:
    """Sayfanın düzenlemeleri, yeni değerler ve görünüşlerle."""
    values = {k: v for e in page.edits if isinstance(e, FormEdit) for k, v in e.values} | values
    styles = {k: v for e in page.edits if isinstance(e, FormEdit) for k, v in e.styles} | styles
    shown = {f.index: f for f in fields_of(page.source, page.index)}
    styles = {k: shown[k].style for k in values  # daha önce seçilmiş yazı tipi, yazı değişince de kalsın
              if shown[k].styled and shown[k].style.font_path != FieldStyle().font_path} | styles
    edit = FormEdit(tuple(sorted(values.items())),
                    tuple(shown[k].shown(v) for k, v in sorted(values.items()) if shown[k].kind not in ("radio", "check"))
                    + tuple(t for k in values if shown[k].kind == "list" for _, t in shown[k].choices),
                    tuple(sorted(styles.items(), key=lambda s: s[0])))
    # Form en altta durur: sonradan konan imza ve yazı üstünde kalsın.
    return edit, *(e for e in page.edits if not isinstance(e, FormEdit))


def restyle(pages: Sequence[PageRef], ref: PageRef, field: Optional[Field], style: FieldStyle) -> dict[int, tuple]:
    """Bir kutunun, field verilmezse belgedeki bütün yazı kutularının görünüşünü değiştirir."""
    result = {}
    for page in pages:
        if page.source is not ref.source:
            continue
        chosen = [f for f in fields_of(page.source, page.index) if f.styled and (
            field is None or (page.index == ref.index and f.index == field.index) or (field.name and f.name == field.name))]
        if any(style_of(page, f) != style for f in chosen):
            now = values_of(page)
            result[page.uid] = _filled(page, {f.index: now[f.index] for f in chosen}, {f.index: style for f in chosen})
    return result


def changes(pages: Sequence[PageRef], ref: PageRef, field: Field, value: str) -> dict[int, tuple]:
    """Alan değişince hangi sayfaların düzenlemesi nasıl değişir. Aynı adlı alanlar birlikte dolar."""
    result = {}
    for page in pages:
        if page.source is not ref.source:
            continue
        old, new = values_of(page), {}
        for f in fields_of(page.source, page.index):
            here = page.index == ref.index and f.index == field.index
            if not here and (not field.name or f.name != field.name):
                continue
            if field.kind in ("radio", "check"):
                new[f.index] = value if here else "" if field.kind == "radio" else old[f.index]
            else:
                new[f.index] = value
        if any(old[k] != v for k, v in new.items()):
            result[page.uid] = _filled(page, new, {})
    return result


# ---------------------------------------------------------------- dosyaya işleme

def _number(doc, xref: int, key: str, default: int = 0) -> int:
    kind, value = doc.xref_get_key(xref, key)
    return int(value) if kind == "int" else default


def _owner(doc, xref: int) -> int:
    """Değerin yazılacağı nesne: aynı adlı kutular ortak bir üst nesneye bağlı olabilir."""
    for _ in range(20):
        if doc.xref_get_key(xref, "T")[0] != "null":
            return xref
        kind, value = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            return xref
        xref = int(value.split()[0])
    return xref


def _inherited_number(doc, xref: int, key: str) -> int:
    for _ in range(20):
        kind, value = doc.xref_get_key(xref, key)
        if kind == "int":
            return int(value)
        kind, value = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            return 0
        xref = int(value.split()[0])
    return 0


def _color(doc, xref: int, key: str, stroke: bool) -> str:
    kind, value = doc.xref_get_key(xref, key)
    parts = value.strip("[] ").split() if kind == "array" else []
    op = {1: "Gg", 3: ("RG", "rg"), 4: "Kk"}.get(len(parts))
    return f"{' '.join(parts)} {op[0 if stroke else 1]}\n" if op else ""


def _keep_style(doc, w, style: FieldStyle) -> None:
    """Dosya yeniden açılınca da aynı görünsün: boy ve renk formun kendi yerine, yazı tipi yanına yazılır."""
    xref, old = w.xref, ""
    for _ in range(20):
        kind, value = doc.xref_get_key(xref, "DA")
        if kind == "string":
            old = value
            break
        kind, value = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            break
        xref = int(value.split()[0])
    name = re.search(r"/(\S+)\s+[\d.]+\s+Tf", old)
    ink = " ".join(f"{c:.3g}" for c in style.color)
    doc.xref_set_key(w.xref, "DA", pymupdf.get_pdf_str(f"{ink} rg /{name[1] if name else 'Helv'} {style.size:g} Tf"))
    doc.xref_set_key(w.xref, STYLE_KEY, pymupdf.get_pdf_str(f"{style.family}|{int(style.bold)}"))


def fill(doc, page, edit: FormEdit, font_at: Callable[[str], pymupdf.Font]) -> None:
    widgets = list(page.widgets())
    xrefs: dict[str, int] = {}
    styles = dict(edit.styles)
    for index, value in edit.values:
        if index >= len(widgets):
            continue
        w = widgets[index]
        kind, owner = _KINDS.get(w.field_type), _owner(doc, w.xref)
        if kind in ("check", "radio"):
            state = w.on_state() or "Yes"
            state = state if isinstance(state, str) else "Yes"
            doc.xref_set_key(w.xref, "AS", f"/{state}" if value else "/Off")
            if value or kind == "check":
                doc.xref_set_key(owner, "V", f"/{state}" if value else "/Off")
            elif not any(v for k, v in edit.values if k < len(widgets) and _owner(doc, widgets[k].xref) == owner):
                doc.xref_set_key(owner, "V", "/Off")
            continue
        style = styles.get(index)
        path = (style or FieldStyle()).font_path
        font = font_at(path)
        if path not in xrefs:
            xrefs[path] = page.insert_font(fontname=f"PPForm{doc.xref_length()}", fontbuffer=font.buffer)
        if style:
            _keep_style(doc, w, style)
        doc.xref_set_key(owner, "V", pymupdf.get_pdf_str(value))
        if owner != w.xref and doc.xref_get_key(w.xref, "V")[0] != "null":
            doc.xref_set_key(w.xref, "V", pymupdf.get_pdf_str(value))
        doc.xref_set_key(owner, "I", "null")
        doc.xref_set_key(w.xref, "AP", f"<</N {_appearance(doc, w, kind, value, font, xrefs[path], style)} 0 R>>")
    # XFA katmanı kalırsa Adobe Reader bizim yazdığımızı değil, oradaki eski değerleri gösterir.
    form = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    if form[0] == "xref":
        doc.xref_set_key(int(form[1].split()[0]), "XFA", "null")
        doc.xref_set_key(int(form[1].split()[0]), "NeedAppearances", "false")
    elif form[0] == "dict":
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm/XFA", "null")
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm/NeedAppearances", "false")


def _wrapped(text: str, font, size: float, width: float) -> list[str]:
    lines = []
    for raw in text.split("\n"):
        line = ""
        for word in raw.split(" "):
            trial = f"{line} {word}" if line else word
            if line and font.text_length(trial, size) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


SMALL_BOX = 46  # bundan alçak kutuda yazı dikeyde ortalanır


def layout(text: str, font, w: float, h: float, size: float, tall: bool, wraps: bool = True) -> tuple[float, list[str]]:
    """Yazının boyu ve satırları: verilen boydan başlar, hiçbir şey kesilmeyecek kadar küçülür."""
    if not wraps:
        text = text.replace("\n", " ")
    size = size or (12.0 if tall else max(4.0, min(h * 0.68, 14.0)))
    while True:
        lines = _wrapped(text, font, size, w - 6) if wraps else [text]
        high = size * 1.2 * len(lines) + (4 if tall else 0) if len(lines) > 1 else size * 1.1
        if size <= 2 or (high <= h and all(font.text_length(line, size) <= w - 4 for line in lines)):
            return size, lines
        size = max(2.0, size - 0.25)


def first_line(count: int, size: float, h: float, tall: bool) -> float:
    """İlk satırın taban çizgisinin kutunun altından yüksekliği."""
    if tall and h > SMALL_BOX:
        return h - 3 - size * 0.95
    return (h - size * 0.72) / 2 if count == 1 else h / 2 + count * size * 0.6 - size * 0.93


def arranged(field: Field, value: str, style: FieldStyle) -> tuple[float, list[str]]:
    """Ekranda gösterirken: kutudaki yazının kaydedilince alacağı boy ve satırlar."""
    from core.editor_engine import _font
    text = "•" * len(value) if field.secret else field.shown(value)
    w, h = field.box[2] - field.box[0], field.box[3] - field.box[1]
    return layout(text, _font(style.font_path), w, h, style.size, field.multiline and h > SMALL_BOX, field.wraps)


def _appearance(doc, w, kind: str, value: str, font, font_xref: int, style: Optional[FieldStyle] = None) -> int:
    turn = _number(doc, w.xref, "MK/R") % 360
    wide, high = w.rect.width, w.rect.height
    if turn % 180:
        wide, high = high, wide
    matrix = {0: "1 0 0 1 0 0", 90: f"0 1 -1 0 {high:g} 0", 180: f"-1 0 0 -1 {wide:g} {high:g}",
              270: f"0 -1 1 0 0 {wide:g}"}.get(turn, "1 0 0 1 0 0")
    out = []
    back, edge = _color(doc, w.xref, "MK/BG", False), _color(doc, w.xref, "MK/BC", True)
    if back:
        out.append(f"q {back}0 0 {wide:g} {high:g} re f Q\n")
    line = w.border_width if w.border_width and w.border_width > 0 else 1
    if edge:
        out.append(f"q {edge}{line:g} w {line / 2:g} {line / 2:g} {wide - line:g} {high - line:g} re S Q\n")
    ink = " ".join(f"{c:g}" for c in w.text_color or (0,))
    ink = f"{ink} {({1: 'g', 3: 'rg', 4: 'k'}).get(len(w.text_color or (0,)), 'g')}"
    if style:
        ink = " ".join(f"{c:.3g}" for c in style.color) + " rg"

    def show(text: str, x: float, y: float, size: float) -> str:
        codes = "".join(f"{font.has_glyph(ord(c)) or 0:04x}" for c in text)
        return f"BT {ink} /F0 {size:g} Tf {x:.2f} {y:.2f} Td <{codes}> Tj ET\n"

    out.append(f"/Tx BMC q 1 1 {max(wide - 2, 0):g} {max(high - 2, 0):g} re W n\n")
    align = _inherited_number(doc, w.xref, "Q")
    size = style.size if style else float(w.text_fontsize or 0)
    if kind == "list":
        size = size or 11.0
        y = high - 2
        for key, text in ((c, c) if isinstance(c, str) else c for c in w.choice_values or ()):
            if key == value:
                out.append(f"q 0.6 0.76 0.85 rg 1 {y - size * 1.25:.2f} {wide - 2:g} {size * 1.25:.2f} re f Q\n")
            out.append(show(visual(text), 3, y - size, size))
            y -= size * 1.25
    else:
        field = Field(0, "", kind, (0, 0, 0, 0), "", tuple(
            (c, c) if isinstance(c, str) else tuple(c) for c in w.choice_values or ()), w.field_flags)
        text = "•" * len(value) if field.secret else field.shown(value)
        text = "".join(c for c in text.replace("\r\n", "\n").replace("\t", " ") if c == "\n" or c.isprintable())
        cells = int(w.text_maxlen or 0) if kind == "text" and w.field_flags & COMB else 0
        tall = field.multiline and high > SMALL_BOX
        size, lines = layout(text, font, wide, high, size, tall, field.wraps)
        if len(lines) > 1 and not field.multiline:  # başka programlar da alt satıra geçsin
            doc.xref_set_key(_owner(doc, w.xref), "Ff", str(w.field_flags | MULTILINE))
        if cells:  # her harfi ayrı kutucuğa yazılan alan (T.C. kimlik no gibi)
            size = min(size, wide / cells * 1.4)
            y = (high - size * 0.72) / 2
            for n, c in enumerate(text[:cells]):
                x = wide / cells * (n + 0.5) - font.text_length(c, size) / 2
                out.append(show(c, x, y, size))
        else:
            y = first_line(len(lines), size, high, tall)
            for part in map(visual, lines):
                free = wide - font.text_length(part, size)
                out.append(show(part, {1: free / 2, 2: free - 3}.get(align, 3), y, size))
                y -= size * 1.2
    out.append("Q EMC\n")
    xref = doc.get_new_xref()
    doc.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[0 0 {wide:g} {high:g}]/Matrix[{matrix}]"
                            f"/Resources<</Font<</F0 {font_xref} 0 R>>>>>>")
    doc.update_stream(xref, "".join(out).encode("latin-1"), new=True)
    return xref


def filled_texts(edits: Iterable) -> Iterable[str]:
    return (t for e in edits if isinstance(e, FormEdit) for t in e.texts)
