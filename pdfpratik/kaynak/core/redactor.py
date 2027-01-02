"""Toplu karartma: kimlik numarası, IBAN, e-posta, telefon ve özel sözleri bulur, geri döndürülemez biçimde siler."""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Sequence

import pymupdf

from core.editor_engine import PageText, RedactEdit, color_patch
from core.pdf_document import MUPDF_LOCK, PageRef, Source, _assemble
from core.search import tr_lower
from core.lang import T_

BLACK, WHITE = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
_looks = itertools.count(-1, -1)  # açık belgelerin görünüm kimlikleriyle çakışmasın
KINDS = {"tckn": T_("T.C. Kimlik Numaraları"), "iban": T_("IBAN Numaraları"), "email": T_("E-posta Adresleri"),
         "phone": T_("Telefon Numaraları")}
SINGLE = {"tckn": T_("T.C. Kimlik No"), "iban": "IBAN", "email": T_("E-posta"), "phone": T_("Telefon"), "word": T_("Özel ifade")}

_GAP = r"[\s\u00a0]?"
PATTERNS = {
    "tckn": re.compile(rf"(?<![\d])[1-9]\d{{2}}{_GAP}\d{{3}}{_GAP}\d{{3}}{_GAP}\d{{2}}(?!\d)"),
    "iban": re.compile(rf"(?<![A-Za-z0-9])[Tt][Rr](?:{_GAP}\d){{24}}(?!\d)"),
    "email": re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,24}(?![\w-])"),
    # 0/+90/0090 önekli veya öneksiz; alan kodu 2, 3, 4 (sabit), 5 (GSM), 850
    "phone": re.compile(r"(?<![\d+])(?:(?:\+|00)90[\s\u00a0.-]?|0[\s\u00a0.-]?)?\(?0?(?:[2-5]\d{2}|850)\)?"
                        r"[\s\u00a0.-]?\d{3}[\s\u00a0.-]?\d{2}[\s\u00a0.-]?\d{2}(?!\d)"),
}


def fold(text: str) -> str:
    """Büyük/küçük harf ve ı/i ayrımını kaldırır (büyük harfli "GIZLI" da bulunsun). Uzunluk değişmez."""
    return "".join(c if len(c) == 1 else "?" for c in (tr_lower(ch).replace("ı", "i") for ch in text))


def valid_tckn(text: str) -> bool:
    """11 hane, sıfırla başlamaz, 10. ve 11. basamak kontrol hanesidir."""
    digits = [int(c) for c in text if c.isdigit()]
    if len(digits) != 11 or not digits[0]:
        return False
    tenth = (sum(digits[0:9:2]) * 7 - sum(digits[1:8:2])) % 10
    return digits[9] == tenth and digits[10] == sum(digits[:10]) % 10


def split_words(text: str) -> list[str]:
    """Virgülle veya satırla ayrılmış özel ifadeler. Tutar gibi rakam arasındaki virgül ayırmaz."""
    parts = re.split(r"\n|;|,(?!\d)|(?<!\d),", text)
    return list(dict.fromkeys(p for p in (" ".join(part.split()) for part in parts) if p))


@dataclass(frozen=True)
class Match:
    kind: str
    text: str
    page: int      # 0'dan başlar; -1: sayfada değil, belge bilgisinde
    first: int = -1
    last: int = -1
    where: str = ""


@dataclass
class Scan:
    source: Source                # karartılacak, şifresiz çalışma kopyası
    matches: list[Match]
    unreadable: list[int]         # yazısı okunamayan (taranmış) sayfalar
    flattened: bool = False       # form alanı veya yorumda eşleşme var, sayfaya işlendi
    attachments: int = 0


def _find(text: str, kinds: Sequence[str], words: Sequence[str]) -> list[tuple[str, int, int]]:
    """(tür, ilk, son+1). Üst üste binen eşleşmelerde ilk bulunan tür kalır."""
    found: list[tuple[str, int, int]] = []

    def add(kind: str, a: int, b: int) -> None:
        if not any(a < y and x < b for _, x, y in found):
            found.append((kind, a, b))

    for kind in ("iban", "tckn", "email", "phone"):  # uzun numaranın içi telefon sanılmasın
        if kind in kinds:
            for m in PATTERNS[kind].finditer(text):
                if kind != "tckn" or valid_tckn(m[0]):
                    add(kind, *m.span())
    low = fold(text)
    for word in words:
        body = r"\s+".join(map(re.escape, fold(word).split()))
        for m in re.finditer(r"(?<!\w)" + body if word[:1].isalnum() else body, low):
            add("word", *m.span())
    return sorted(found, key=lambda f: f[1])


def _page_string(page: PageText) -> tuple[str, list[int]]:
    """Harfler, satır aralarında boşlukla; ikinci değer her konumun harf sırasıdır (-1: eklenen boşluk)."""
    text, where, line = [], [], None
    for i, ch in enumerate(page.chars):
        if line is not None and ch.line != line:
            text.append("\n")
            where.append(-1)
        line = ch.line
        for c in ch.c or "?":  # "fi" gibi bitişik harf iki konum tutar
            text.append(c)
            where.append(i)
    return "".join(text), where


def _aside(doc) -> Iterable[tuple[str, str]]:
    """Sayfa yazısı olmayan ama metin taşıyan yerler: form alanları ve yorumlar."""
    for page in doc:
        for widget in page.widgets() or ():
            yield T_("Form alanı"), str(widget.field_value or "")
        for annot in page.annots() or ():
            if annot.type[0] not in (pymupdf.PDF_ANNOT_POPUP, pymupdf.PDF_ANNOT_WIDGET):
                yield T_("Yorum"), annot.info.get("content") or ""


def scan(pages: Sequence[PageRef], base: Source, kinds: Sequence[str], words: Sequence[str],
         report: Callable[[int, int], None] = lambda done, total: None) -> Scan:
    from core.security import drop_hidden_layers

    with MUPDF_LOCK:
        doc = _assemble(pages, base)
        try:
            drop_hidden_layers(doc)  # görünmeyen katmandaki yazı ne taranır ne karartılırdı
            flattened = any(_find(text, kinds, words) for _, text in _aside(doc))
            if flattened:
                doc.bake()
            data = doc.tobytes(garbage=2, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)
        finally:
            doc.close()
    source = Source(data, base.name)
    matches, unreadable = [], []
    for n, ref in enumerate(source.refs()):
        report(n, len(source.sizes))
        page = PageText(ref)
        text, where = _page_string(page)
        if not text.strip():
            with MUPDF_LOCK:
                if source.doc[n].get_images() or source.doc[n].get_drawings():
                    unreadable.append(n)
            continue
        for kind, a, b in _find(text, kinds, words):
            chars = [i for i in where[a:b] if i >= 0]
            matches.append(Match(kind, " ".join(text[a:b].split()), n, chars[0], chars[-1]))
    with MUPDF_LOCK:
        extra = [(T_("Belge bilgisi"), str(v)) for v in (source.doc.metadata or {}).values() if v]
        extra += [(T_("Yer imi"), item[1]) for item in source.doc.get_toc()]
        attachments = source.doc.embfile_count()
    for where_text, value in extra:
        for kind, a, b in _find(value, kinds, words):
            matches.append(Match(kind, value[a:b], -1, where=where_text))
    return Scan(source, matches, unreadable, flattened, attachments)


@dataclass
class Outcome:
    data: bytes          # karartılmış, henüz diske yazılmamış PDF
    left: dict[str, list[str]]  # bütün denemelere rağmen izi kalan ifade -> kaldığı yerler
    pages: list[int]     # karartılan sayfalar


def _cover(ref: PageRef, spans: Sequence[tuple[int, int]], black: bool, whole: bool = False) -> PageRef:
    """Harf aralıklarını karartır. `whole`: ince şerit yetmedi, harflerin bütün kutusu silinsin."""
    page = PageText(ref)
    strips, covers = [], []
    for first, last in spans:
        for line, box in page.boxes(first, last):
            # Resmin içindeki harfler tam örtülsün, ama alt ve üst satıra taşmasın.
            pad = min(box.width(), box.height()) * (0 if line.hidden or whole else 0.08)
            covers.append(box.adjusted(-0.2, pad, 0.2, -pad).getCoords() if line.direction[0]
                          else box.adjusted(pad, -0.2, -pad, 0.2).getCoords())
        if not whole:
            strips.extend(page.erase_boxes(first, last))
    strips = strips or covers
    patches = () if black else tuple(color_patch(ref, box) for box in covers)
    return replace(ref, edits=(RedactEdit(tuple(strips), BLACK if black else WHITE, patches, tuple(covers)),),
                   look=next(_looks))


def _rendered(refs: Sequence[PageRef], source: Source, gone: Sequence[str]) -> bytes:
    with MUPDF_LOCK:
        doc = _assemble(refs, source)
        try:
            _scrub_elsewhere(doc, gone)
            return doc.tobytes(garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)
        finally:
            doc.close()


def apply(result: Scan, chosen: Sequence[Match], black: bool = True) -> Outcome:
    """Seçilenleri siler; yerlerini siyahla veya (`black` False ise) sayfanın kendi rengiyle örter. İz kalıp kalmadığını denetler; kalan izler için yeniden dener."""
    secrets = list(dict.fromkeys(m.text for m in chosen))
    picked = set(chosen)
    kept = [_bare(m.text) for m in result.matches if m not in picked]
    # İşareti kaldırılan bir yerde bilerek bırakılan ifade ne başka yerden silinir ne de iz sayılır.
    gone = [s for s in secrets if not any(_bare(s) in k for k in kept)]
    by_page: dict[int, list[tuple[int, int]]] = {}
    for m in chosen:
        if m.page >= 0:
            by_page.setdefault(m.page, []).append((m.first, m.last))
    refs = [_cover(ref, by_page[n], black) if n in by_page else ref for n, ref in enumerate(result.source.refs())]
    data = _rendered(refs, result.source, gone)
    left = _left(data, gone)
    for _ in range(2):
        if not left:
            break
        source = Source(data, result.source.name)
        again = []
        for ref in source.refs():
            page = PageText(ref)
            text, where = _page_string(page)
            low = fold(text)
            spans = []
            for secret in left:
                lead = r"(?<!\w)" if secret[:1].isalnum() else ""
                for m in re.finditer(lead + _loose(secret).pattern, low):
                    chars = [i for i in where[m.start():m.end()] if i >= 0]
                    spans.append((chars[0], chars[-1]))
            again.append(_cover(ref, spans, black, True) if spans else ref)
        data = _rendered(again, source, left)
        left = _left(data, gone)
    return Outcome(data, left, sorted(by_page))


def _left(data: bytes, secrets: Sequence[str]) -> dict[str, list[str]]:
    with MUPDF_LOCK:
        doc = pymupdf.open(stream=data, filetype="pdf")
        try:
            return {s: places for s in secrets if (places := remains(doc, s))}
        finally:
            doc.close()


def _bare(text: str) -> str:
    return "".join(fold(text).split())


def _loose(text: str) -> re.Pattern:
    return re.compile(r"\s*".join(map(re.escape, _bare(text))))


def _scrub_elsewhere(doc, secrets: Sequence[str]) -> None:
    """Aynı ifadeyi belge bilgisi, yer imi ve bağlantı adreslerinden de siler."""
    patterns = [_loose(s) for s in secrets]

    def hit(value: str) -> bool:
        return any(p.search(fold(value)) for p in patterns)

    def cover(value: str) -> str:
        for p in patterns:
            for m in reversed(list(p.finditer(fold(value)))):
                value = value[:m.start()] + "███" + value[m.end():]
        return value

    meta = {k: v for k, v in (doc.metadata or {}).items() if k not in ("format", "encryption")}
    if any(hit(str(v or "")) for v in meta.values()):
        doc.set_metadata({k: cover(str(v or "")) for k, v in meta.items()})
    if doc.get_xml_metadata() and hit(doc.get_xml_metadata()):
        doc.del_xml_metadata()
    toc = doc.get_toc()
    if any(hit(item[1]) for item in toc):
        doc.set_toc([[level, cover(title), page] for level, title, page in toc])
    for page in doc:
        for link in page.get_links():
            if link.get("uri") and hit(link["uri"]):
                page.delete_link(link)
    # Tasarım programlarının özel verisi ve küçük sayfa resimleri, sayfanın karartılmamış halini taşıyabilir.
    for xref in range(1, doc.xref_length()):
        for key in ("PieceInfo", "Thumb"):
            if doc.xref_get_key(xref, key)[0] != "null":
                doc.xref_set_key(xref, key, "null")
    # Yazdırma programları görünen yazının bir kopyasını erişilebilirlik etiketlerinde ve sayfa kodunda taşır.
    if secrets and doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")[0] != "null":
        for xref in range(1, doc.xref_length()):
            if any(hit(value) for value in _strings(doc, xref)):
                doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", "null")
                doc.xref_set_key(doc.pdf_catalog(), "MarkInfo", "null")
                break
    for xref in range(1, doc.xref_length()):
        for key in doc.xref_get_keys(xref):
            kind, value = doc.xref_get_key(xref, key)
            if kind == "string" and hit(value):
                doc.xref_set_key(xref, key, "null" if key in ("ActualText", "Alt", "E") else pymupdf.get_pdf_str(cover(value)))
        if doc.xref_is_stream(xref):
            if doc.xref_get_key(xref, "Subtype")[1] not in ("null", "/Form", "/XML"):
                continue
            body = doc.xref_stream(xref) or b""
            if doc.xref_get_key(xref, "Type")[1] == "/Metadata":
                if hit(body.decode("utf-8", "ignore")):
                    doc.update_stream(xref, b" ")
            elif b"/ActualText" in body or b"/Alt" in body or b"/E" in body:
                clean = _INLINE.sub(lambda m: b"" if hit(_plain(m[1])) else m[0], body)
                if clean != body:
                    doc.update_stream(xref, clean)
        else:  # iç içe sözlüklerdeki yazılar (bağlantı eylemleri gibi)
            old = doc.xref_object(xref, compressed=True, ascii=True)
            new = _STRING.sub(lambda m: pymupdf.get_pdf_str(cover(_plain(m[0].encode("latin-1", "ignore"))))
                              if hit(_plain(m[0].encode("latin-1", "ignore"))) else m[0], old)
            if new != old:
                doc.update_object(xref, new)


_STRING = re.compile(r"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|(?<!<)<(?!<)[0-9A-Fa-f\s]*>", re.S)
_INLINE = re.compile(rb"/(?:ActualText|Alt|E)\s*(\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>)", re.S)


def _plain(raw: bytes) -> str:
    """PDF dizesini yazıya çevirir."""
    if raw[:1] == b"<":
        digits = re.sub(rb"[^0-9A-Fa-f]", b"", raw)
        data = bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
    else:
        special = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
        data = re.sub(rb"\\([0-7]{1,3}|.)", lambda m: bytes([int(m[1], 8) & 255]) if m[1].isdigit()
                      else special.get(m[1], m[1]), raw[1:-1], flags=re.S)
    if data[:2] in (b"\xfe\xff", b"\xff\xfe"):
        return data.decode("utf-16", "ignore")
    return data.decode("latin-1")


def _strings(doc, xref: int) -> Iterable[str]:
    for key in doc.xref_get_keys(xref):
        kind, value = doc.xref_get_key(xref, key)
        if kind == "string":
            yield value


ON_PAGE = T_("{0}. sayfadaki yazı")


def on_page(where: str) -> bool:
    """Kalan iz sayfada görünen yazıda mı, yoksa dosyanın içindeki kayıtta mı?"""
    before, after = ON_PAGE.split("{0}")
    return where.startswith(before) and where.endswith(after) and where[len(before):len(where) - len(after)].isdigit()


def remains(doc, secret: str) -> list[str]:
    """İfadenin hâlâ bulunduğu yerler: sayfadaki yazılar veya dosyanın içindeki görünmeyen kayıtlar."""
    # Karartılmamış, bir kelimenin içinde kalan aynı harfler sayılmaz (ör. "Ali" ve "kalite").
    lead = r"(?<!\w)" if secret[:1].isalnum() else ""
    seen = re.compile(lead + _loose(secret).pattern)
    places = [ON_PAGE.format(page.number + 1) for page in doc if seen.search(fold(page.get_text()))]
    plain = "".join(secret.split()).lower()
    if len(plain) < 5:
        return places
    wide = plain.encode("utf-16-be")
    forms = {plain.encode("utf-8"), wide, wide.hex().encode()}
    owner = {}  # nesne -> ait olduğu sayfa ve ne olduğu
    for page in doc:
        n = page.number + 1
        owner[page.xref] = T_("{0}. sayfanın kaydı").format(n)
        owner.update({x: T_("{0}. sayfanın içeriği").format(n) for x in page.get_contents()})
        owner.update({item[0]: T_("{0}. sayfanın içeriği").format(n) for item in page.get_xobjects()})
        owner.update({link["xref"]: T_("{0}. sayfadaki bağlantı adresi").format(n) for link in page.get_links() if link.get("xref")})
        owner.update({a[0]: T_("{0}. sayfadaki not").format(n) for a in page.annot_xrefs() if a[0] not in owner})
    for xref in range(1, doc.xref_length()):
        body = doc.xref_object(xref, compressed=True).encode("utf-8", "ignore")
        if doc.xref_is_stream(xref) and doc.xref_get_key(xref, "Subtype")[1] not in ("/Image", "/Type1C", "/OpenType",
                                                                                     "/CIDFontType0C"):
            body += doc.xref_stream(xref) or b""
        body = body.lower()
        if any(form in body for form in forms):
            place = owner.get(xref) or (T_("belgeye ekli dosya") if doc.xref_get_key(xref, "Type")[1] == "/EmbeddedFile"
                                        else T_("sayfalarda görünmeyen bir belge kaydı"))
            if place not in places:
                places.append(place)
    return places
