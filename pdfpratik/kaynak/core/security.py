"""Güvenlik: AES-256 şifreleme, izinler, kilit açma ve gizli verilerden arındırma. Toplu karartma: core/redactor.py"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Iterable, Iterator

import pymupdf
from core.lang import T_

PRINT = pymupdf.PDF_PERM_PRINT
COPY = pymupdf.PDF_PERM_COPY
MODIFY = pymupdf.PDF_PERM_MODIFY
FORM = pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM
EVERYTHING = (pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ | pymupdf.PDF_PERM_COPY
              | pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM
              | pymupdf.PDF_PERM_ASSEMBLE | pymupdf.PDF_PERM_ACCESSIBILITY)


@dataclass(frozen=True)
class Protection:
    """Kaydederken uygulanacak koruma. Verilmezse dosyanın kendi koruması aynen kalır."""
    password: str = ""        # açma şifresi; boş ve owner da boşsa koruma kaldırılır
    owner: str = ""           # kısıtları kaldırma şifresi
    allow_print: bool = True
    allow_copy: bool = True
    allow_modify: bool = True

    @property
    def restricted(self) -> bool:
        return not (self.allow_print and self.allow_copy and self.allow_modify)

    def save_options(self) -> dict:
        if not self.password and not self.owner:
            return {"encryption": pymupdf.PDF_ENCRYPT_NONE}
        allowed = pymupdf.PDF_PERM_ACCESSIBILITY
        if self.allow_print:
            allowed |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
        if self.allow_copy:
            allowed |= pymupdf.PDF_PERM_COPY
        if self.allow_modify:
            allowed |= (pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM
                        | pymupdf.PDF_PERM_ASSEMBLE)
        # Kısıt varken izin parolası boşsa açma parolası kullanılamaz: o parolayı bilen kısıtları da aşardı.
        owner = self.owner or ("" if self.restricted else self.password) or secrets.token_urlsafe(24)
        return {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": self.password, "owner_pw": owner,
                "permissions": int(allowed)}


def strength(password: str) -> tuple[int, str]:
    """Parola gücü: 0 boş, 1 zayıf, 2 orta, 3 güçlü."""
    if not password:
        return 0, ""
    kinds = sum(bool(re.search(p, password)) for p in (r"[a-zçğıöşü]", r"[A-ZÇĞİÖŞÜ]", r"\d", r"[^\w\s]|_"))
    different = len(set(password))
    common = re.fullmatch(r"(?i)(1234567890|123456\d*|qwerty\w*|password\d*|parola\d*|sifre\d*|şifre\d*|(.)\2*)", password)
    if common or len(password) < 8 or different < 5:
        return 1, T_("Zayıf")
    if (len(password) >= 12 and kinds >= 3 or len(password) >= 16) and different >= 8:
        return 3, T_("Güçlü")
    return 2, T_("Orta")


LABELS = (("title", T_("Başlık")), ("author", T_("Yazar")), ("subject", T_("Konu")), ("keywords", T_("Anahtar kelimeler")),
          ("creator", T_("Oluşturan program")), ("producer", T_("PDF üreticisi")), ("creationDate", T_("Oluşturma tarihi")),
          ("modDate", T_("Değiştirme tarihi")))


def describe_metadata(doc: pymupdf.Document) -> list[tuple[str, str]]:
    found = []
    for key, label in LABELS:
        value = (doc.metadata or {}).get(key)
        if value:
            if key.endswith("Date") and value.startswith("D:") and len(value) >= 10:
                value = f"{value[8:10]}.{value[6:8]}.{value[2:6]}"
            found.append((label, value))
    if doc.get_xml_metadata():
        found.append((T_("Ek bilgi kaydı"), "var"))
    return found


# ------------------------------------------------------------------ gizli veriler

@dataclass(frozen=True)
class Trace:
    key: str
    title: str
    count: int
    detail: str = ""
    warning: str = ""

    @property
    def meaning(self) -> str:
        return MEANINGS[self.key]

    @property
    def summary(self) -> str:
        """Ne silindiğini tek satırda anlatır."""
        return f"{self.title} ({self.detail or T_('{0} adet').format(self.count)})"


MEANINGS = {
    "metadata": T_("Belgeyi kimin, hangi programla ve ne zaman hazırladığını gösterir."),
    "javascript": T_("Belge açılınca çalışabilen küçük program parçaları."),
    "actions": T_("Belge açılınca kendiliğinden bir yere gitme, yazdırma gibi komutlar."),
    "comments": T_("Sayfada görünmeyen notlar."),
    "layers": T_("Kapatılmış, sayfada görünmeyen çizim ve yazı katmanları."),
    "hidden_text": T_("Sayfada görünmeyen ama seçilip kopyalanabilen yazı."),
    "attachments": T_("PDF'in içine eklenmiş başka dosyalar."),
    "thumbnails": T_("Sayfaların küçük resimleri. Belge değişse de eski halini gösterebilir."),
    "history": T_("Belgenin önceki kayıtları. Sildiğin bir yazı burada hâlâ duruyor olabilir."),
}


def _objects(doc) -> Iterator[int]:
    return iter(range(1, doc.xref_length()))


def _has(doc, xref: int, key: str) -> bool:
    try:
        return doc.xref_get_key(xref, key)[0] != "null"
    except Exception:
        return False


def _scripts(doc) -> list[int]:
    return [x for x in _objects(doc) if _has(doc, x, "JS") or doc.xref_get_key(x, "S")[1] == "/JavaScript"]


def _actions(doc) -> list[tuple[int, str]]:
    found = [(x, "AA") for x in _objects(doc) if _has(doc, x, "AA")]
    catalog = doc.pdf_catalog()
    kind, value = doc.xref_get_key(catalog, "OpenAction")
    if kind == "dict" or kind == "xref" and _has(doc, int(value.split()[0]), "S"):
        found.append((catalog, "OpenAction"))  # yalnızca eylem; sayfa hedefi zararsızdır
    return found


def _hidden_annots(page) -> list[int]:
    """Ekranda görünmeyen notlar: gizli, görüntülenmez veya yalnızca yazdırılmaz işaretliler."""
    flags = pymupdf.PDF_ANNOT_IS_HIDDEN | pymupdf.PDF_ANNOT_IS_NO_VIEW | pymupdf.PDF_ANNOT_IS_INVISIBLE
    return [a.xref for a in page.annots() or () if a.flags & flags and a.type[0] != pymupdf.PDF_ANNOT_POPUP]


def hidden_layers(doc) -> set[int]:
    try:
        return {x for x, info in doc.get_ocgs().items() if not info["on"]}
    except Exception:
        return set()


def _hidden_text(page) -> bool:
    return any(s["type"] == 3 or s["opacity"] == 0 for s in page.get_texttrace())


def inspect(doc: pymupdf.Document, raw: bytes = b"") -> list[Trace]:
    """Belgede kalan gizli veriler. `raw`, dosyanın asıl baytlarıdır; eski kayıtlar oradan anlaşılır."""
    meta = describe_metadata(doc)
    names = sorted({a.info.get("title") or "" for page in doc for a in page.annots() or ()} - {"", "PDFPratik"})
    comments = sum(len(_hidden_annots(page)) for page in doc)
    pages = sum(map(_hidden_text, doc))
    ends = raw.count(b"startxref")
    older = max(0, ends - 1 - (b"/Linearized" in raw[:2048]))
    thumbs = sum(_has(doc, page.xref, "Thumb") for page in doc)
    private = sum(_has(doc, x, "PieceInfo") for x in _objects(doc))
    return [
        Trace("metadata", T_("Yazar, program ve tarih bilgileri"), len(meta) + len(names) + private,
              ", ".join(filter(None, [*(f"{k[0].lower() + k[1:] if k[:3] != 'PDF' else k}: {v if len(v) < 60 else v[:57] + '…'}" for k, v in meta),
                                      T_("not yazan: {0}").format(', '.join(names)) if names else "",
                                      T_("düzenleme programının bıraktığı kayıtlar") if private and not meta else ""]))),
        Trace("javascript", T_("Gömülü JavaScript"), len(_scripts(doc))),
        Trace("actions", T_("Kendiliğinden çalışan eylemler"), len(_actions(doc))),
        Trace("comments", T_("Gizli yorumlar"), comments),
        Trace("layers", T_("Gizli katmanlar"), len(hidden_layers(doc))),
        Trace("hidden_text", T_("Görünmeyen yazılar"), pages, T_("{0} sayfada").format(pages) if pages else "",
              T_("Taranmış belgede arama ve yazı seçme bununla çalışır. Silinsin istiyorsan işaretle.") if pages else ""),
        Trace("attachments", T_("Ekli dosyalar"), doc.embfile_count(),
              ", ".join(doc.embfile_names()[:3]) if doc.embfile_count() else ""),
        Trace("thumbnails", T_("Gömülü küçük resimler"), thumbs),
        Trace("history", T_("Eski kayıt geçmişi"), older, T_("{0} eski sürüm").format(older) if older else ""),
    ]


EVERY_TRACE = ("metadata", "javascript", "actions", "comments", "layers", "hidden_text", "attachments",
               "thumbnails", "history")


def sanitize(doc: pymupdf.Document, what: Iterable[str] = EVERY_TRACE) -> None:
    """Seçilen gizli verileri siler; görünen sayfa içeriğine dokunmaz."""
    what = set(what)
    if "comments" in what:
        for page in doc:
            for xref in _hidden_annots(page):
                page.delete_annot(page.load_annot(xref))
    if "layers" in what:
        drop_hidden_layers(doc)
    if "actions" in what:
        for xref, key in _actions(doc):
            doc.xref_set_key(xref, key, "null")
    if "javascript" in what:
        for xref in _scripts(doc):
            for key in ("JS", "S"):
                doc.xref_set_key(xref, key, "null")
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "Names")
        if kind == "dict":
            doc.xref_set_key(doc.pdf_catalog(), "Names/JavaScript", "null")
        elif kind == "xref":
            doc.xref_set_key(int(value.split()[0]), "JavaScript", "null")
    doc.scrub(attached_files="attachments" in what, clean_pages=False, embedded_files="attachments" in what,
              hidden_text="hidden_text" in what, javascript="javascript" in what, metadata="metadata" in what,
              redactions=False, remove_links=False, reset_fields=False, reset_responses=False,
              thumbnails="thumbnails" in what, xml_metadata="metadata" in what)
    if "thumbnails" in what:
        for page in doc:
            doc.xref_set_key(page.xref, "Thumb", "null")
    if "metadata" in what:
        doc.xref_set_key(-1, "Info", "null")
        for xref in _objects(doc):
            for key in ("PieceInfo", "LastModified", "Metadata"):
                if _has(doc, xref, key):
                    doc.xref_set_key(xref, key, "null")
        for page in doc:
            for annot in page.annots() or ():
                if _has(doc, annot.xref, "T"):
                    doc.xref_set_key(annot.xref, "T", "null")


def clean_metadata(doc: pymupdf.Document) -> None:
    """Kimlik bırakan bilgileri ve gömülü JavaScript'i siler; sayfa içeriğine dokunmaz."""
    sanitize(doc, ("metadata", "javascript", "thumbnails"))


# ------------------------------------------------------------------ gizli katmanlar

def _tokens(data: bytes) -> Iterator[tuple[int, int, bytes]]:
    """Sayfa akışının sözcükleri: (baş, son, sözcük). Yazı dizeleri ve gömülü resimler tek parça sayılır."""
    i, n = 0, len(data)
    space, stop = b"\0\t\n\f\r ", b"\0\t\n\f\r ()<>[]{}/%"
    while i < n:
        c = data[i:i + 1]
        if c in space:
            i += 1
            continue
        start = i
        if c == b"%":
            while i < n and data[i:i + 1] not in b"\r\n":
                i += 1
            continue
        if c == b"(":
            depth = 0
            while i < n:
                c = data[i:i + 1]
                if c == b"\\":
                    i += 1
                elif c == b"(":
                    depth += 1
                elif c == b")":
                    depth -= 1
                    if not depth:
                        break
                i += 1
            i += 1
        elif data[i:i + 2] in (b"<<", b">>"):
            i += 2
        elif c == b"<":
            i = data.find(b">", i) + 1 or n
        elif c in b"[]{}>)":
            i += 1
        else:
            i += 1
            while i < n and data[i:i + 1] not in stop:
                i += 1
        word = data[start:i]
        yield start, i, word
        if word == b"ID":  # gömülü resim: ikili veri EI'ye kadar
            end = re.compile(rb"[\s]EI(?=[\s]|$)").search(data, i)
            i = end.end() if end else n


def _without_layers(data: bytes, hidden: set[bytes]) -> bytes:
    """`/OC /ad BDC … EMC` arasındaki gizli bölümleri çıkarır. Çizim durumu (q, Q, cm) korunur."""
    out, last, depth, cut_at = [], 0, 0, None
    before: list[bytes] = []
    starts: list[int] = []
    for start, end, word in _tokens(data):
        if word in (b"BDC", b"BMC"):
            depth += 1
            if cut_at is None and word == b"BDC" and before[-2:-1] == [b"/OC"] and before[-1][1:] in hidden:
                cut_at = depth
                out.append(data[last:starts[-2]])
        elif word == b"EMC":
            if cut_at == depth:
                cut_at, last = None, end
            depth = max(0, depth - 1)
        before, starts = [*before[-2:], word], [*starts[-2:], start]
    if cut_at is None:
        out.append(data[last:])
    return b" ".join(out)


def drop_hidden_layers(doc) -> int:
    """Kapalı katmanların içeriğini dosyadan gerçekten siler."""
    hidden = hidden_layers(doc)
    if not hidden:
        return 0

    def is_hidden(value: str) -> bool:
        number = int(value.split()[0])
        if number in hidden:
            return True
        members = doc.xref_get_key(number, "OCGs")[1]  # OCMD: üyelerinin hepsi gizliyse
        numbers = {int(n) for n in re.findall(r"(\d+) 0 R", members)}
        return bool(numbers) and numbers <= hidden

    for page in doc:
        page.clean_contents()
        for annot in list(page.annots() or ()):
            kind, value = doc.xref_get_key(annot.xref, "OC")
            if kind == "xref" and is_hidden(value):
                page.delete_annot(annot)
    streams = {page.xref: page.get_contents() for page in doc}
    for xref in _objects(doc):
        kind = doc.xref_get_key(xref, "Subtype")[1]
        if kind not in ("/Form", "/Image"):
            continue
        layer, value = doc.xref_get_key(xref, "OC")
        if layer == "xref" and is_hidden(value):
            if kind == "/Image":  # yerine tek saydam nokta
                doc.update_stream(xref, b"\x80")
                for key, new in (("Width", "1"), ("Height", "1"), ("BitsPerComponent", "1"), ("ImageMask", "true"),
                                 ("ColorSpace", "null"), ("SMask", "null"), ("Mask", "null"), ("Decode", "null"),
                                 ("DecodeParms", "null")):
                    doc.xref_set_key(xref, key, new)
            else:
                doc.update_stream(xref, b" ")
                doc.xref_set_key(xref, "Resources", "<<>>")
            doc.xref_set_key(xref, "OC", "null")
        elif kind == "/Form":
            streams[xref] = [xref]
    for owner, contents in streams.items():
        names = set()
        kind, value = doc.xref_get_key(owner, "Resources")
        holder, prefix = (int(value.split()[0]), "") if kind == "xref" else (owner, "Resources/")
        kind, value = doc.xref_get_key(holder, prefix + "Properties")
        if kind == "xref":
            value = doc.xref_object(int(value.split()[0]))
        elif kind != "dict":
            continue
        for name, number in re.findall(r"/([^\s/<>\[\]()]+)\s+(\d+) 0 R", value):
            if is_hidden(f"{number} 0 R"):
                names.add(name.encode("latin-1", "ignore"))
        for xref in contents if names else ():
            data = doc.xref_stream(xref)
            clean = _without_layers(data, names)
            if clean != data:
                doc.update_stream(xref, clean)
    everything = len(hidden) == len(doc.get_ocgs())
    for xref in hidden:
        doc.xref_set_key(xref, "Name", "(-)")
    catalog = doc.pdf_catalog()
    if everything:
        doc.xref_set_key(catalog, "OCProperties", "null")
    else:  # boşalan katmanların adı da listeden çıksın
        kind, value = doc.xref_get_key(catalog, "OCProperties")
        target = int(value.split()[0]) if kind == "xref" else None
        value = doc.xref_object(target) if target else value
        value = re.sub(r"\b(\d+) 0 R\b", lambda m: "" if int(m[1]) in hidden else m[0], value)
        doc.update_object(target, value) if target else doc.xref_set_key(catalog, "OCProperties", value)
    return len(hidden)
