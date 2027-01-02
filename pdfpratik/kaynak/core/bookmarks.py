"""Yer imleri. Her sayfa kendi yer imlerini taşır; sayfa taşınınca, silinince yer imi de onunla gider."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence
from weakref import WeakKeyDictionary

from core.pdf_document import MUPDF_LOCK, PageRef, PdfDocument, Source
from core.lang import T_

_cache: "WeakKeyDictionary[Source, dict[int, tuple[Mark, ...]]]" = WeakKeyDictionary()


@dataclass(frozen=True)
class Mark:
    level: int
    title: str
    y: float = 36.0  # sayfanın başından uzaklık, punto


def source_marks(source: Source) -> dict[int, tuple[Mark, ...]]:
    """Dosyanın kendi yer imleri: sayfa sırası -> yer imleri."""
    if source not in _cache:
        found: dict[int, list[Mark]] = {}
        with MUPDF_LOCK:
            try:
                entries = source.doc.get_toc(simple=False)
            except Exception:  # bozuk yer imi ağacı belgeyi açmaya engel olmasın
                entries = []
        for level, title, page, *rest in entries:
            to = rest[0].get("to") if rest and isinstance(rest[0], dict) else None
            if page > 0:
                found.setdefault(page - 1, []).append(Mark(level, title.strip() or T_("Adsız"), float(to.y) if to else 36.0))
        _cache[source] = {k: tuple(v) for k, v in found.items()}
    return _cache[source]


def marks_of(ref: PageRef) -> tuple[Mark, ...]:
    return ref.marks if ref.marks is not None else source_marks(ref.source).get(ref.index, ())


def outline(pages: Sequence[PageRef]) -> list[tuple[PageRef, int, Mark]]:
    """Belge sırasıyla (sayfa, sayfadaki sırası, yer imi)."""
    return [(ref, k, mark) for ref in pages for k, mark in enumerate(marks_of(ref))]


def toc(pages: Sequence[PageRef]) -> list[list]:
    """PyMuPDF `set_toc` biçimi. Düzey atlayan yer imleri bir üsttekine yaklaştırılır."""
    entries, previous = [], 0
    where = {ref.uid: n for n, ref in enumerate(pages, 1)}
    for ref, _, mark in outline(pages):
        previous = min(mark.level, previous + 1)
        entries.append([previous, mark.title, where[ref.uid], mark.y])
    return entries


def add(document: PdfDocument, uid: int, title: str, y: float = 36.0) -> int:
    """Yer imini ekler, sayfadaki sırasını döndürür."""
    level = 1
    for ref, _, mark in outline(document.pages):
        if document.index_of(ref.uid) > document.index_of(uid) or ref.uid == uid and mark.y > y:
            break
        level = mark.level
    marks = list(marks_of(document.page(uid)))
    at = next((k for k, m in enumerate(marks) if m.y > y), len(marks))
    marks.insert(at, Mark(level, title, y))
    document.set_marks({uid: marks})
    return at


def rename(document: PdfDocument, uid: int, k: int, title: str) -> None:
    marks = list(marks_of(document.page(uid)))
    if title.strip() and title != marks[k].title:
        marks[k] = replace(marks[k], title=title.strip())
        document.set_marks({uid: marks})


def remove(document: PdfDocument, uid: int, k: int) -> None:
    """Yalnızca bu yer imini siler; altındakiler bir üst düzeye çıkar."""
    entries = outline(document.pages)
    start = next(n for n, (ref, j, _) in enumerate(entries) if (ref.uid, j) == (uid, k))
    level = entries[start][2].level
    lifted = set()
    for ref, j, mark in entries[start + 1:]:
        if mark.level <= level:
            break
        lifted.add((ref.uid, j))
    changes = {}
    for ref in document.pages:
        keep = [replace(m, level=m.level - 1) if (ref.uid, j) in lifted else m
                for j, m in enumerate(marks_of(ref)) if (ref.uid, j) != (uid, k)]
        if tuple(keep) != marks_of(ref):
            changes[ref.uid] = keep
    document.set_marks(changes)
