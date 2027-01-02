"""Belge çekirdeği.

Açılan her dosya bellekte değişmeyen bir `Source` olarak tutulur; düzenleme yalnızca
`PageRef` listesini değiştirir. Böylece sıralama/silme/döndürme anlıktır, Ctrl+Z
kaydettikten sonra bile çalışır ve sayfa içeriği hiçbir aşamada yeniden sıkıştırılmaz.
"""
from __future__ import annotations

import io
import itertools
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

import pymupdf
from PySide6.QtCore import QObject, Signal

from core.undo_manager import UndoManager
from core.lang import T_

# MuPDF iş parçacığı güvenli değildir: bütün çağrılar bu kilitten geçer.
MUPDF_LOCK = threading.RLock()
pymupdf.TOOLS.mupdf_display_errors(False)

PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
OFFICE_EXTS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"}
TEXT_EXTS = {".txt"}
ALL_EXTS = PDF_EXTS | IMAGE_EXTS | OFFICE_EXTS | TEXT_EXTS

A4 = (595.0, 842.0)
_ids = itertools.count(1)


class PdfError(Exception):
    """Kullanıcıya olduğu gibi gösterilebilecek Türkçe hata."""


class PasswordRequired(PdfError):
    def __init__(self, path, wrong: bool = False):
        super().__init__(T_("Bu dosya şifreli."))
        self.path = path
        self.wrong = wrong


class Source:
    """Bellekteki, değişmeyen kaynak PDF."""

    def __init__(self, data: bytes, name: str, password: Optional[str] = None):
        self.id = next(_ids)
        self.data = data
        self.name = name
        self.password = password
        with MUPDF_LOCK:
            try:
                self.doc = pymupdf.open(stream=data, filetype="pdf")
            except Exception as exc:
                raise PdfError(T_("“{0}” açılamadı: dosya bozuk veya geçerli bir PDF değil.").format(name)) from exc
            # DİKKAT: `needs_pass`, parola girildikten SONRA okunursa MuPDF çözme anahtarını
            # sıfırlar ve kaydedilen sayfalar boş çıkar. Yalnızca burada, bir kez okunur.
            self.encrypted = bool(self.doc.needs_pass)
            rights = self.doc.authenticate(password) if self.encrypted and password else 0
            if self.encrypted and not rights:
                raise PasswordRequired(name, wrong=bool(password))
            if self.doc.page_count == 0:
                raise PdfError(T_("“{0}” içinde sayfa yok.").format(name))
            try:
                self.sizes = [(p.rect.width, p.rect.height) for p in self.doc]
                self.signed = self.doc.get_sigflags() > 0
                # Parolasız açılan ama izinleri kısıtlı dosyalar da korumalıdır.
                self.protected = bool((self.doc.metadata or {}).get("encryption"))
                self.permissions = int(self.doc.permissions)
                self.owner = not self.protected or bool(rights & 4)
            except Exception as exc:
                raise PdfError(T_("“{0}” okunamadı: sayfa yapısı bozuk.").format(name)) from exc

    @property
    def page_count(self) -> int:
        return len(self.sizes)

    def permits(self, right: int) -> bool:
        """Belgeyi koruyan kişi bu işe (yazdırma, kopyalama, değiştirme) izin vermiş mi?"""
        return self.owner or bool(self.permissions & right)

    def unlock(self, password: str) -> bool:
        """Yönetici şifresi doğruysa kısıtları kaldırır."""
        with MUPDF_LOCK:
            doc = pymupdf.open(stream=self.data, filetype="pdf")
            rights = doc.authenticate(password)
            doc.close()
        if rights & 4:
            self.owner, self.password = True, password
        return self.owner

    def open_copy(self) -> pymupdf.Document:
        doc = pymupdf.open(stream=self.data, filetype="pdf")
        if self.password:
            doc.authenticate(self.password)
        return doc

    def refs(self) -> list["PageRef"]:
        return [PageRef(self, i) for i in range(self.page_count)]

    def __del__(self):
        doc = getattr(self, "doc", None)
        if doc is not None:
            try:
                with MUPDF_LOCK:
                    doc.close()
            except Exception:
                pass


@dataclass(frozen=True, eq=False)
class PageRef:
    source: Source
    index: int
    rotation: int = 0  # kaynak sayfanın kendi açısına eklenen dönüş
    uid: int = field(default_factory=lambda: next(_ids))
    edits: tuple = ()  # core.editor_engine düzenlemeleri, uygulanma sırasıyla
    crop: Optional[tuple[float, float, float, float]] = None
    look: int = 0  # edits + crop değiştikçe yenilenen kimlik (görünüm önbelleği için)
    marks: Optional[tuple] = None  # core.bookmarks.Mark listesi; None ise kaynağın kendi yer imleri
    before: Optional[tuple[int, int]] = None  # yeni hali çizilene kadar gösterilecek eski görünüm

    @property
    def base_size(self) -> tuple[float, float]:
        if self.crop:
            return self.crop[2] - self.crop[0], self.crop[3] - self.crop[1]
        return self.source.sizes[self.index]

    @property
    def view(self) -> tuple[Source, int]:
        """Düzenlemeleri işlenmiş görünümün kaynağı ve sayfa sırası."""
        if not self.edits and not self.crop:
            return self.source, self.index
        from core.editor_engine import view_of
        return view_of(self)

    @property
    def face(self) -> tuple[int, int]:
        """Sayfanın görünümünü tanıtan anahtar. `view`den farkı: düzenlemeleri işlemez, beklemez."""
        return (-self.look, 0) if self.edits or self.crop else (self.source.id, self.index)

    @property
    def size(self) -> tuple[float, float]:
        w, h = self.base_size
        return (h, w) if self.rotation % 180 else (w, h)


# --------------------------------------------------------------------- yükleme

def _image_to_pdf(path: Path) -> bytes:
    """Resmi, piksellerine dokunmadan PDF sayfasına koyar (JPEG yeniden sıkıştırılmaz)."""
    from PIL import Image, ImageSequence

    raw = path.read_bytes()
    out = pymupdf.open()
    try:
        with Image.open(io.BytesIO(raw)) as im:
            multi = getattr(im, "n_frames", 1) > 1 and im.format == "TIFF"
            passthrough = im.format in {"JPEG", "PNG"} and not multi
            for frame in ImageSequence.Iterator(im) if multi else [im]:
                w, h = frame.size
                angle = {3: 180, 6: 90, 8: 270}.get(frame.getexif().get(274, 1), 0)
                if passthrough:
                    data = raw
                else:
                    buf = io.BytesIO()
                    ok = frame.mode in {"1", "L", "LA", "RGB", "RGBA"}
                    (frame if ok else frame.convert("RGBA")).save(buf, "PNG")
                    data = buf.getvalue()
                box = A4 if h >= w else (A4[1], A4[0])
                scale = min(box[0] / w, box[1] / h)
                page = out.new_page(width=w * scale, height=h * scale)
                page.insert_image(page.rect, stream=data)
                if angle:
                    page.set_rotation(angle)
        return out.tobytes(deflate=True)
    finally:
        out.close()


def _office_to_pdf(path: Path) -> bytes:
    from core.office import OfficeMissing, to_pdf

    if not path.exists():
        raise FileNotFoundError(path)
    try:
        return to_pdf(path)
    except OfficeMissing as exc:
        raise PdfError(T_("“{0}” çevrilemedi. Word, Excel ve PowerPoint dosyalarını PDF'e çevirmek için bu bilgisayarda Microsoft Office veya ücretsiz LibreOffice kurulu olmalı.").format(path.name)) from exc


def load_source(path, password: Optional[str] = None) -> Source:
    path = Path(path)
    ext = path.suffix.lower()
    try:
        if ext in IMAGE_EXTS:
            with MUPDF_LOCK:
                data = _image_to_pdf(path)
        elif ext in PDF_EXTS:
            data = path.read_bytes()
        elif ext in OFFICE_EXTS:
            data = _office_to_pdf(path)
        elif ext in TEXT_EXTS:
            from core.plain_text import to_pdf
            data = to_pdf(path.read_bytes())
        else:
            raise PdfError(T_("“{0}” desteklenmeyen bir dosya türü.").format(path.name))
    except PdfError:
        raise
    except FileNotFoundError as exc:
        raise PdfError(T_("“{0}” bulunamadı. Taşınmış veya silinmiş olabilir.").format(path.name)) from exc
    except PermissionError as exc:
        raise PdfError(T_("“{0}” okunamadı: erişim izni yok.").format(path.name)) from exc
    except Exception as exc:
        raise PdfError(T_("“{0}” açılamadı: dosya bozuk olabilir.").format(path.name)) from exc
    return Source(data, path.name, password)


# --------------------------------------------------------------------- kaydetme

def _breathe() -> None:
    """Uzun iş arka plandayken sayfalar arasında sırayı bırakır; pencere donmasın."""
    if threading.current_thread() is not threading.main_thread():
        MUPDF_LOCK.release()
        time.sleep(0.004)
        MUPDF_LOCK.acquire()


def _assemble(pages: Sequence[PageRef], base: Source) -> pymupdf.Document:
    """Sayfa listesinden yeni PDF kurar. Temel belgenin bağlantı, form ve yer imleri korunur."""
    use_base = any(p.source is base for p in pages)
    out = base.open_copy() if use_base else pymupdf.open()
    offsets: dict[int, int] = {}
    extra_toc = False
    if use_base:
        offsets[base.id] = 0
    for ref in pages:
        src = ref.source
        if src.id not in offsets:
            offsets[src.id] = out.page_count
            out.insert_pdf(src.doc)
            extra_toc = extra_toc or bool(src.doc.get_toc())
    extra_toc = extra_toc or any(p.marks is not None for p in pages)
    order, used = [], set()
    for ref in pages:
        n = offsets[ref.source.id] + ref.index
        if n in used:  # çoğaltılmış sayfa: birindeki düzenleme ötekine geçmesin diye ayrı kopya
            n = out.page_count
            out.insert_pdf(ref.source.doc, from_page=ref.index, to_page=ref.index)
        used.add(n)
        order.append(n)
    if order != list(range(out.page_count)):
        out.select(order)
    if any(p.edits or p.crop for p in pages):
        from core.editor_engine import FontBook, apply_edits
        fonts = FontBook(pages)
        for i, ref in enumerate(pages):
            if ref.edits or ref.crop:
                apply_edits(out, i, ref.edits, ref.crop, fonts)
                _breathe()
    for i, ref in enumerate(pages):
        if ref.rotation:
            page = out[i]
            page.set_rotation((page.rotation + ref.rotation) % 360)
    if extra_toc:
        from core.bookmarks import toc
        out.set_toc(toc(pages))
    return out


@contextmanager
def atomic_target(path):
    """Önce geçici dosyaya yazdırır, sonra yerine koyar: yarım kalan kayıt eski dosyayı bozamaz."""
    path = Path(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".pdfpratik_", suffix=".tmp", dir=path.parent)
        os.close(fd)
        yield tmp
        os.replace(tmp, path)
        tmp = None
    except PermissionError as exc:
        raise PdfError(
            T_("“{0}” kaydedilemedi. Dosya başka bir programda açık olabilir veya bu klasöre yazma iznin yok.").format(path.name)
        ) from exc
    except InterruptedError:  # kullanıcı vazgeçti
        raise
    except OSError as exc:
        raise PdfError(T_("“{0}” kaydedilemedi: {1}").format(path.name, exc.strerror or exc)) from exc
    except PdfError:
        raise
    except Exception as exc:
        raise PdfError(T_("“{0}” kaydedilemedi: {1}").format(path.name, exc)) from exc
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)


def _save_options(pages: Sequence[PageRef], base: Source, protection) -> dict:
    options = {"garbage": 2, "deflate": True}
    if protection is not None:
        return options | protection.save_options()
    keep = base.protected and any(p.source is base for p in pages)
    return options | {"encryption": pymupdf.PDF_ENCRYPT_KEEP if keep else pymupdf.PDF_ENCRYPT_NONE}


def write_pdf(pages: Sequence[PageRef], base: Source, path, protection=None, clean=False) -> None:
    """`protection` (core.security.Protection) verilmezse dosyanın kendi koruması sürer.

    `clean`: True ise üstveri silinir; core.security.EVERY_TRACE adlarından bir küme de verilebilir.
    """
    with atomic_target(path) as tmp, MUPDF_LOCK:
        out = _assemble(pages, base)
        try:
            out.save(tmp, **_finish(out, pages, base, protection, clean))
        finally:
            out.close()


def _finish(out, pages, base, protection, clean) -> dict:
    """İstenen temizliği yapar, kaydetme ayarlarını döndürür."""
    options = _save_options(pages, base, protection)
    if clean:
        from core.security import clean_metadata, sanitize
        clean_metadata(out) if clean is True else sanitize(out, clean)
        options["garbage"] = 3  # bağı koparılan nesneler dosyada kalmasın
    return options


def pdf_bytes(pages: Sequence[PageRef], base: Source, protection=None, clean=()) -> bytes:
    """Kaydedilecek dosyanın, diske yazılmamış hali."""
    with MUPDF_LOCK:
        out = _assemble(pages, base)
        try:
            return out.tobytes(**_finish(out, pages, base, protection, clean))
        finally:
            out.close()


def build_pdf_bytes(pages: Sequence[PageRef], base: Source) -> bytes:
    """Dönüştürücüler için: dönüşleri sayfaya işlenmiş, şifresiz, yalnızca bellekte duran PDF."""
    with MUPDF_LOCK:
        out = _assemble(pages, base)
        try:
            out.bake()  # vurgu, not ve form alanları da görünümün parçası olsun
            if all(not p.rotation and p.cropbox == p.mediabox for p in out):
                return out.tobytes(garbage=1, encryption=pymupdf.PDF_ENCRYPT_NONE)
            flat = pymupdf.open()
            try:
                for n, page in enumerate(out):
                    if not page.rotation and page.cropbox == page.mediabox:
                        flat.insert_pdf(out, from_page=n, to_page=n)
                        continue
                    target = flat.new_page(width=page.rect.width, height=page.rect.height)
                    turn = page.rotation
                    page.set_rotation(0)
                    target.show_pdf_page(target.rect, out, n, rotate=-turn)
                return flat.tobytes(garbage=1)
            finally:
                flat.close()
        finally:
            out.close()


def split_pages(pages: Sequence[PageRef], cut_uids: Iterable[int]) -> list[list[PageRef]]:
    """`cut_uids` içindeki her sayfadan SONRA böler."""
    cuts, parts, current = set(cut_uids), [], []
    for ref in pages:
        current.append(ref)
        if ref.uid in cuts:
            parts.append(current)
            current = []
    if current:
        parts.append(current)
    return parts


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for n in itertools.count(2):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise AssertionError


# ---------------------------------------------------------------------- model

@dataclass
class Preview:
    """Bir işlemin yeni sekmede gösterilen, henüz kaydedilmemiş sonucu."""
    text: str                       # ne yapıldığı
    origin: Optional[Path] = None   # üzerine kaydedilebilecek asıl dosya
    warning: str = ""
    switch_text: str = ""           # aynı işlemin öbür seçeneği (karartma rengi)
    switch: Optional[Callable[[], None]] = None
    group: Optional[list] = None    # aynı işlemin öbür sonuçları: hepsi birlikte kaydedilebilsin


class PdfDocument(QObject):
    pages_changed = Signal()
    state_changed = Signal()  # ad, değişiklik durumu veya geri alma durumu

    def __init__(self, base: Source, pages: Optional[Sequence[PageRef]] = None,
                 path=None, title: Optional[str] = None, parent=None, preview: Optional[Preview] = None):
        super().__init__(parent)
        self.base = base
        self.path: Optional[Path] = Path(path) if path else None
        self._title = title or base.name
        self.pages: tuple[PageRef, ...] = tuple(pages if pages is not None else base.refs())
        self._first = self.pages  # açıldığı andaki hali: “Orijinale Dön”
        self._history: UndoManager[tuple[PageRef, ...]] = UndoManager()
        self._saved = self.pages if self.path else None
        self.preview = preview
        self._finished = self.pages if preview else None

    @property
    def title(self) -> str:
        return self.path.name if self.path else self._title

    @property
    def dirty(self) -> bool:
        return self.pages != self._saved

    @property
    def finished_bytes(self) -> Optional[bytes]:
        """İşlem sonucuna dokunulmadıysa dosya baytı baytına budur; yeniden kurulup büyütülmez."""
        return self.base.data if self._finished is not None and self.pages == self._finished else None

    @property
    def can_undo(self) -> bool:
        return self._history.can_undo

    @property
    def can_redo(self) -> bool:
        return self._history.can_redo

    @property
    def breaks_signature(self) -> bool:
        return self.dirty and any(s.signed for s in {p.source for p in self.pages})

    @property
    def loses_encryption(self) -> bool:
        """Şifreli bir dosyadan gelen sayfalar şifresiz bir çıktıya mı yazılacak?"""
        used = {p.source for p in self.pages}
        out_encrypted = self.base in used and self.base.encrypted
        return not out_encrypted and any(s.encrypted for s in used)

    def _apply(self, pages: Iterable[PageRef]) -> None:
        pages = tuple(pages)
        if pages == self.pages:
            return
        self._history.push(self.pages)
        self._show(pages)

    def _show(self, pages: tuple[PageRef, ...]) -> None:
        self.pages = pages
        self.pages_changed.emit()
        self.state_changed.emit()

    def undo(self) -> bool:
        if not self.can_undo:
            return False
        self._show(self._history.undo(self.pages))
        return True

    def redo(self) -> bool:
        if not self.can_redo:
            return False
        self._show(self._history.redo(self.pages))
        return True

    @property
    def changed(self) -> bool:
        """Belge açıldığı andaki halinden farklı mı? Kaydedilmiş olması bunu değiştirmez."""
        return self.pages != self._first

    def page_changed(self, uid: int) -> bool:
        first = next((p for p in self._first if p.uid == uid), None)
        return first is not None and first != self.page(uid)

    def revert(self, uid: Optional[int] = None) -> None:
        """Belgeyi veya tek sayfayı açıldığı andaki haline döndürür. Tek adımdır, geri alınabilir."""
        if uid is None:
            self._apply(self._first)
        elif self.page_changed(uid):
            first = next(p for p in self._first if p.uid == uid)
            self._apply(first if p.uid == uid else p for p in self.pages)

    def page(self, uid: int) -> Optional[PageRef]:
        return next((p for p in self.pages if p.uid == uid), None)

    def set_edits(self, uid: int, edits: Iterable) -> None:
        self.set_many_edits({uid: edits})

    def set_many_edits(self, changes: dict[int, Iterable]) -> None:
        """Birden çok sayfayı tek geri alma adımında değiştirir."""
        def updated(p: PageRef) -> PageRef:
            edits = tuple(changes[p.uid])
            if p.edits == edits:
                return p
            return replace(p, edits=edits, look=next(_ids), before=p.face)

        self._apply(updated(p) if p.uid in changes else p for p in self.pages)

    def set_marks(self, changes: dict[int, Iterable]) -> None:
        """Sayfaların yer imlerini tek geri alma adımında değiştirir."""
        self._apply(replace(p, marks=tuple(changes[p.uid])) if p.uid in changes else p for p in self.pages)

    def set_crops(self, crops: dict[int, tuple[float, float, float, float]]) -> None:
        self._apply(replace(p, crop=crops[p.uid], look=next(_ids), before=None)
                    if p.uid in crops else p for p in self.pages)

    def index_of(self, uid: int) -> int:
        return next((i for i, p in enumerate(self.pages) if p.uid == uid), -1)

    def move(self, uids: Iterable[int], gap: int) -> None:
        """Seçili sayfaları, mevcut düzende `gap` numaralı aralığa taşır."""
        uids = set(uids)
        moving = [p for p in self.pages if p.uid in uids]
        before = [p for p in self.pages[:gap] if p.uid not in uids]
        after = [p for p in self.pages[gap:] if p.uid not in uids]
        self._apply(before + moving + after)

    def delete(self, uids: Iterable[int]) -> None:
        uids = set(uids)
        rest = [p for p in self.pages if p.uid not in uids]
        if not rest:
            raise PdfError(T_("Belgede en az bir sayfa kalmalı."))
        self._apply(rest)

    def duplicate(self, uids: Iterable[int]) -> list[int]:
        """Her sayfanın kopyasını hemen arkasına koyar; kopyaların kimliklerini döndürür."""
        uids, out, new = set(uids), [], []
        for p in self.pages:
            out.append(p)
            if p.uid in uids:
                copy = replace(p, uid=next(_ids), marks=())
                out.append(copy)
                new.append(copy.uid)
        self._apply(out)
        return new

    def rotate(self, uids: Iterable[int], angle: int = 90) -> None:
        uids = set(uids)
        self._apply(
            replace(p, rotation=(p.rotation + angle) % 360) if p.uid in uids else p
            for p in self.pages
        )

    def insert(self, sources: Iterable[Source], gap: int) -> list[int]:
        new = [ref for s in sources for ref in s.refs()]
        self._apply(self.pages[:gap] + tuple(new) + self.pages[gap:])
        return [r.uid for r in new]

    def mark_throwaway(self) -> None:
        """Program kendisi açtı, içinde kullanıcının işi yok: kapanırken sorulmaz, kurtarmaya yazılmaz."""
        self._saved = self.pages

    def mark_saved(self, path, pages: tuple[PageRef, ...]) -> None:
        self.path = Path(path) if path else None
        self._saved = pages
        self.preview = None
        self.state_changed.emit()
