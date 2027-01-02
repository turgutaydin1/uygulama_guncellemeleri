"""İki PDF'i karşılaştırır: kelime farkları, resim ve çizim farkları, işaretli rapor."""
from __future__ import annotations

import difflib
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

import numpy
import pymupdf
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from core.arabic import visual
from core.pdf_document import MUPDF_LOCK, PageRef
from core.renderer import render
from core.lang import T_

Box = tuple[float, float, float, float]  # sayfanın ekranda durduğu halinde, punto
RED, GREEN = (0.86, 0.15, 0.15), (0.09, 0.64, 0.29)
SHOT = 900       # görsel karşılaştırmada sayfa genişliği, piksel
SMALL = 250_000  # bu büyüklüğe kadar kelime dizileri doğrudan karşılaştırılır


@dataclass(frozen=True)
class Word:
    text: str
    page: int
    box: Box
    line: tuple[int, int]


@dataclass
class Change:
    kind: str                    # added, removed, visual
    text: str
    old_page: Optional[int]      # A belgesindeki yeri
    new_page: Optional[int]      # B belgesindeki yeri
    old_boxes: list[Box] = field(default_factory=list)
    new_boxes: list[Box] = field(default_factory=list)


@dataclass
class Result:
    pairs: list[tuple[Optional[int], Optional[int]]]  # eşleşen sayfalar, okuma sırasıyla
    changes: list[Change]
    unread: bool = False  # yazısı olmayan (taranmış) sayfa var; yalnızca görüntü karşılaştırıldı

    def of_pair(self, pair) -> list[Change]:
        a, b = pair
        return [c for c in self.changes if (c.old_page, c.new_page) == (a, b)]


def words_of(ref: PageRef, number: int) -> list[Word]:
    with MUPDF_LOCK:
        view, index = ref.view
        page = view.doc[index]
        raw = page.get_text("words", sort=False)
        turn = page.rotation_matrix
        w, h = page.rect.width, page.rect.height
        del page
    found = []
    for x0, y0, x1, y1, text, block, line, _ in raw:
        r = pymupdf.Rect(x0, y0, x1, y1) * turn
        r.normalize()
        found.append(Word(text, number, _spin(tuple(r), w, h, ref.rotation), (block, line)))
    return found


def _spin(box: Box, w: float, h: float, turn: int) -> Box:
    x0, y0, x1, y1 = box
    return {0: box, 90: (h - y1, x0, h - y0, x1), 180: (w - x1, h - y1, w - x0, h - y0),
            270: (y0, w - x1, y1, w - x0)}[turn % 360]


# ------------------------------------------------------------------ yazı

def _anchors(a: Sequence[str], b: Sequence[str]) -> list[tuple[int, int]]:
    """İki tarafta da yalnızca bir kez geçen kelimelerin, sırası bozulmayan en uzun eşleşmesi."""
    ca, cb = Counter(a), Counter(b)
    place = {w: j for j, w in enumerate(b) if cb[w] == 1}
    both = [(i, place[w]) for i, w in enumerate(a) if ca[w] == 1 and w in place]
    tails, back, chain = [], [], []  # en uzun artan altdizi
    for k, (_, j) in enumerate(both):
        at = bisect_left(tails, j)
        back.append(chain[at - 1] if at else -1)
        if at == len(tails):
            tails.append(j)
            chain.append(k)
        else:
            tails[at], chain[at] = j, k
    path, k = [], chain[-1] if chain else -1
    while k >= 0:
        path.append(both[k])
        k = back[k]
    return path[::-1]


def differences(a: Sequence[str], b: Sequence[str]) -> list[tuple[int, int, int, int]]:
    """Aynı olmayan bölümler: (a baş, a son, b baş, b son). Büyük belgede de hızlıdır."""
    out: list[tuple[int, int, int, int]] = []
    todo = [(0, len(a), 0, len(b))]
    while todo:
        a0, a1, b0, b1 = todo.pop()
        while a0 < a1 and b0 < b1 and a[a0] == b[b0]:
            a0, b0 = a0 + 1, b0 + 1
        while a0 < a1 and b0 < b1 and a[a1 - 1] == b[b1 - 1]:
            a1, b1 = a1 - 1, b1 - 1
        if a0 == a1 or b0 == b1:
            if a0 < a1 or b0 < b1:
                out.append((a0, a1, b0, b1))
            continue
        if (a1 - a0) * (b1 - b0) <= SMALL:
            match = difflib.SequenceMatcher(None, a[a0:a1], b[b0:b1], autojunk=False)
            out += [(a0 + i, a0 + j, b0 + k, b0 + n) for tag, i, j, k, n in match.get_opcodes() if tag != "equal"]
            continue
        fixed = _anchors(a[a0:a1], b[b0:b1])
        if not fixed:
            out.append((a0, a1, b0, b1))
            continue
        i, j = a0, b0
        for x, y in fixed:
            todo.append((i, a0 + x, j, b0 + y))
            i, j = a0 + x + 1, b0 + y + 1
        todo.append((i, a1, j, b1))
    return sorted(out)


def _rows(words: Sequence[Word]) -> list[Box]:
    """Aynı satırdaki komşu kelimeler tek kutu olur."""
    rows: list[list] = []
    for w in words:
        if rows and rows[-1][0] == (w.page, w.line):
            x = rows[-1][1]
            rows[-1][1] = (min(x[0], w.box[0]), min(x[1], w.box[1]), max(x[2], w.box[2]), max(x[3], w.box[3]))
        else:
            rows.append([(w.page, w.line), w.box])
    return [box for _, box in rows]


def _by_page(words: Sequence[Word]) -> dict[int, list[Word]]:
    pages: dict[int, list[Word]] = {}
    for w in words:
        pages.setdefault(w.page, []).append(w)
    return pages


def pair_pages(n: int, m: int, votes: Counter) -> list[tuple[Optional[int], Optional[int]]]:
    """Sayfaları ortak kelimelerine göre sırayla eşler. Yazısı olmayan sayfalar aradaki yerlerine oturur."""
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            # Küçük pay, kelimesi eşleşmeyen sayfaları da mümkünse yan yana getirir.
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + votes[(i, j)] + 0.01)
    pairs: list[tuple[Optional[int], Optional[int]]] = []
    i = j = 0
    while i < n and j < m:
        if best[i][j] == best[i + 1][j + 1] + votes[(i, j)] + 0.01:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            pairs.append((i, None))
            i += 1
        else:
            pairs.append((None, j))
            j += 1
    return pairs + [(k, None) for k in range(i, n)] + [(None, k) for k in range(j, m)]


# ------------------------------------------------------------------ görüntü

def _gray(ref: PageRef, width: int) -> numpy.ndarray:
    from PySide6.QtGui import QTransform

    base = width if ref.rotation % 180 == 0 else round(width * ref.base_size[0] / ref.base_size[1])
    image = render(*ref.view, max(16, base))
    if ref.rotation:
        image = image.transformed(QTransform().rotate(ref.rotation))
    image = image.convertToFormat(QImage.Format.Format_Grayscale8)
    data = numpy.frombuffer(image.constBits(), numpy.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, :image.width()].copy()


def _same_size(a: numpy.ndarray, b: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])

    def fit(x):
        if x.shape == (h, w):
            return x
        out = numpy.full((h, w), 255, numpy.uint8)
        out[:x.shape[0], :x.shape[1]] = x
        return out
    return fit(a), fit(b)


def _spread(x: numpy.ndarray, how, r: int = 1) -> numpy.ndarray:
    """Her noktanın çevresindeki en koyu/en açık değer; yarım piksellik kaymalar fark sayılmaz."""
    padded = numpy.pad(x, r, mode="edge")
    h, w = x.shape
    out = x
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out = how(out, padded[dy:dy + h, dx:dx + w])
    return out


def masks(a: numpy.ndarray, b: numpy.ndarray, limit: int = 40) -> tuple[numpy.ndarray, numpy.ndarray]:
    """(yalnızca eskide olan, yalnızca yenide olan) noktalar."""
    x, y = a.astype(numpy.int16), b.astype(numpy.int16)
    old = _spread(y, numpy.minimum) - x > limit      # eskide koyu, yenide çevresiyle birlikte açık
    new = _spread(x, numpy.minimum) - y > limit
    return old, new


def overlay(old: Optional[PageRef], new: Optional[PageRef], width: int) -> QImage:
    """İki sayfa üst üste: ortak bölümler soluk gri, silinenler kırmızı, eklenenler yeşil."""
    pages = [ref and _gray(ref, width) for ref in (old, new)]
    known = next(p for p in pages if p is not None)
    a, b = (p if p is not None else numpy.full_like(known, 255) for p in pages)
    a, b = _same_size(a, b)
    gone, came = masks(a, b)
    both = 255 - (255 - numpy.minimum(a, b).astype(numpy.uint16)) * 45 // 100
    out = numpy.repeat(both.astype(numpy.uint8)[:, :, None], 3, axis=2)
    for mask, source, color in ((gone, a, RED), (came, b, GREEN)):
        near = _spread(mask.astype(numpy.uint8), numpy.maximum).astype(bool) & (source < 235)
        ink = (255 - source[near].astype(numpy.float32))[:, None] / 255
        ink = numpy.clip(ink * 1.6, 0.45, 1)
        out[near] = (255 * (1 - ink) + numpy.array(color, numpy.float32) * 255 * ink).astype(numpy.uint8)
    out = numpy.ascontiguousarray(out)
    h, w, _ = out.shape
    return QImage(out.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()


def visual_regions(old: PageRef, new: PageRef, skip_old: Sequence[Box], skip_new: Sequence[Box]) -> list[Box]:
    """Yazı dışındaki (logo, imza, tablo, resim) farkların kutuları."""
    import cv2

    a, b = _same_size(_gray(old, SHOT), _gray(new, SHOT))
    scale = SHOT / new.size[0]
    different = numpy.logical_or(*masks(a, b)).astype(numpy.uint8)
    for ref, boxes in ((old, skip_old), (new, skip_new)):
        k = SHOT / ref.size[0]
        for x0, y0, x1, y1 in boxes:
            different[max(0, int(y0 * k) - 3):int(y1 * k) + 4, max(0, int(x0 * k) - 3):int(x1 * k) + 4] = 0
    joined = cv2.dilate(different, numpy.ones((19, 19), numpy.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(joined)
    boxes = []
    for n, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if int(different[labels == n].sum()) < 25:
            continue
        boxes.append(((x + 6) / scale, (y + 6) / scale, (x + w - 6) / scale, (y + h - 6) / scale))
    return sorted(boxes, key=lambda r: (r[1], r[0]))[:40]


# ------------------------------------------------------------------ karşılaştırma

def _short(words: Sequence[Word]) -> str:
    text = " ".join(w.text for w in words)
    return text if len(text) <= 160 else text[:157] + "…"


def compare(old: Sequence[PageRef], new: Sequence[PageRef],
            report: Callable[[int, int], None] = lambda done, total: None) -> Result:
    total, done = len(old) + len(new) + max(len(old), len(new)), 0
    sides: list[list[Word]] = []
    for pages in (old, new):
        words: list[Word] = []
        for n, ref in enumerate(pages):
            report(done, total)
            done += 1
            words += words_of(ref, n)
        sides.append(words)
    a, b = sides
    gaps = differences([w.text for w in a], [w.text for w in b])

    votes: Counter = Counter()
    i = j = 0
    for a0, a1, b0, b1 in [*gaps, (len(a), len(a), len(b), len(b))]:
        votes.update((a[i + k].page, b[j + k].page) for k in range(a0 - i))
        i, j = a1, b1
    pairs = pair_pages(len(old), len(new), votes)
    to_new = {x: y for x, y in pairs if x is not None}
    to_old = {y: x for x, y in pairs if y is not None}

    changes: list[Change] = []
    for a0, a1, b0, b1 in gaps:
        for page, words in _by_page(a[a0:a1]).items():
            changes.append(Change("removed", _short(words), page, to_new.get(page), _rows(words)))
        for page, words in _by_page(b[b0:b1]).items():
            changes.append(Change("added", _short(words), to_old.get(page), page, [], _rows(words)))

    texts = [_by_page(side) for side in sides]
    for x, y in pairs:
        report(min(done, total - 1), total)
        done += 1
        if x is None or y is None:
            if x is not None and x not in texts[0]:
                changes.append(Change("removed", T_("Sayfa"), x, None, [(0, 0, *old[x].size)]))
            if y is not None and y not in texts[1]:
                changes.append(Change("added", T_("Sayfa"), None, y, [], [(0, 0, *new[y].size)]))
            continue
        left, right = ([w.box for w in side.get(n, ())] for side, n in zip(texts, (x, y)))
        for box in visual_regions(old[x], new[y], left, right):
            changes.append(Change("visual", T_("Resim veya çizim farkı"), x, y, [box], [box]))
    order = {pair: n for n, pair in enumerate(pairs)}

    def key(c: Change):
        box = (c.new_boxes or c.old_boxes)[0]
        return order[(c.old_page, c.new_page)], box[1], box[0]
    changes.sort(key=key)
    unread = any(n not in texts[k] for k, pages in enumerate((old, new)) for n in range(len(pages)))
    return Result(pairs, changes, unread)


def summary(changes: Sequence[Change]) -> str:
    names = (("added", "ekleme"), ("removed", "silme"), ("visual", T_("görsel fark")))
    counts = Counter(c.kind for c in changes)
    return ", ".join(f"{counts[k]} {name}" for k, name in names if counts[k])


def page_title(pair) -> str:
    a, b = pair
    if a is None:
        return T_("Sayfa {0} (yeni sayfa)").format(b + 1)
    if b is None:
        return T_("Eski sayfa {0} (kaldırılmış)").format(a + 1)
    return T_("Sayfa {0}").format(b + 1) if a == b else T_("Sayfa {0} (eskide {1})").format(b + 1, a + 1)


class CompareThread(QThread):
    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, old: Sequence[PageRef], new: Sequence[PageRef], parent=None):
        super().__init__(parent)
        self.old, self.new = tuple(old), tuple(new)

    def _report(self, done: int, total: int) -> None:
        if self.isInterruptionRequested():
            raise InterruptedError
        self.progress.emit(done, total)

    def run(self) -> None:
        try:
            self.done.emit(compare(self.old, self.new, self._report))
        except InterruptedError:
            pass
        except Exception as exc:
            self.failed.emit(str(exc))


class OverlayThread(QThread):
    """Görsel fark görüntülerini istendikçe hazırlar; en son istenenler önce."""
    ready = Signal(object, int, object)  # sayfa çifti, genişlik, QImage

    def __init__(self, old: Sequence[PageRef], new: Sequence[PageRef], parent=None):
        super().__init__(parent)
        self.old, self.new = tuple(old), tuple(new)
        self.wanted: list[tuple[tuple, int]] = []

    def run(self) -> None:
        while not self.isInterruptionRequested():
            try:
                pair, width = self.wanted.pop(0)
            except IndexError:
                self.msleep(30)
                continue
            a, b = pair
            try:
                image = overlay(None if a is None else self.old[a], None if b is None else self.new[b], width)
            except Exception:
                image = QImage()
            self.ready.emit(pair, width, image)


# ------------------------------------------------------------------ rapor

def report_bytes(result: Result, old: Sequence[PageRef], new: Sequence[PageRef], names: tuple[str, str],
                 report: Callable[[int, int], None] = lambda done, total: None) -> bytes:
    """Özet sayfası ve ardından farklı olan her sayfa: solda eski, sağda yeni, farklar kutulu."""
    from core.editor_engine import font_families, font_file
    from core.pdf_document import Source, build_pdf_bytes

    regular = str(font_file(font_families()[0], False, False))
    bold = str(font_file(font_families()[0], True, False))
    changed = [pair for pair in result.pairs if result.of_pair(pair)]
    flat = [Source(build_pdf_bytes(pages, pages[0].source), name) for pages, name in zip((old, new), names)]
    out = pymupdf.open()
    try:
        def write(page, x, y, text, size=10.0, file=regular, color=(0.06, 0.09, 0.16)):
            page.insert_text((x, y), visual(text), fontsize=size, fontname="B" if file is bold else "R", fontfile=file,
                             color=color)

        def cut(text: str, width: float, size: float) -> str:
            font = pymupdf.Font(fontfile=regular)
            while text and font.text_length(text, size) > width:
                text = text[:-2].rstrip("…") + "…" if len(text) > 2 else ""
            return text

        with MUPDF_LOCK:
            page = out.new_page()
            write(page, 50, 64, T_("Karşılaştırma Raporu"), 20, bold)
            write(page, 50, 92, cut(T_("Eski sürüm: {0} ({1} sayfa)").format(names[0], len(old)), 495, 10))
            write(page, 50, 108, cut(T_("Yeni sürüm: {0} ({1} sayfa)").format(names[1], len(new)), 495, 10))
            write(page, 50, 132, T_("Toplam: {0}").format(summary(result.changes) or T_("fark yok")), 11, bold)
            y = 158
            for pair in changed:
                lines = result.of_pair(pair)
                for text, size, file, color in [(f"{page_title(pair)}: {summary(lines)}", 10.5, bold, None),
                                                *((c.text, 9, regular, c.kind) for c in lines)]:
                    if y > 790:
                        page, y = out.new_page(), 60
                    if color is None:
                        y += 6
                        write(page, 50, y, text, size, file)
                    else:
                        sign = {"added": "+", "removed": "−", "visual": "•"}[color]
                        tint = {"added": GREEN, "removed": RED, "visual": (0.92, 0.35, 0.05)}[color]
                        write(page, 62, y, cut(f"{sign} {text}", 480, size), size, file, tint)
                    y += 14
        for n, pair in enumerate(changed):
            report(n, len(changed))
            sizes = [refs[k].size if k is not None else None for refs, k in zip((old, new), pair)]
            known = [s for s in sizes if s]
            wide, high = max(s[0] for s in known), max(s[1] for s in known)
            with MUPDF_LOCK:
                page = out.new_page(width=2 * wide + 60, height=high + 74)
                write(page, 20, 24, f"{page_title(pair)}: {summary(result.of_pair(pair))}", 13, bold)
                for side, (number, size) in enumerate(zip(pair, sizes)):
                    left = 20 + side * (wide + 20)
                    write(page, left, 44, T_("Eski sürüm") if side == 0 else T_("Yeni sürüm"), 10)
                    frame = pymupdf.Rect(left, 54, left + (size[0] if size else wide), 54 + (size[1] if size else high))
                    if size:
                        page.show_pdf_page(frame, flat[side].doc, number)
                    else:
                        write(page, left + 12, 80, T_("Bu sürümde karşılığı yok."), 11)
                    page.draw_rect(frame, color=(0.75, 0.73, 0.7), width=0.7)
                    for change in result.of_pair(pair):
                        tint = {"added": GREEN, "removed": RED, "visual": (0.92, 0.35, 0.05)}[change.kind]
                        for box in change.old_boxes if side == 0 else change.new_boxes:
                            r = pymupdf.Rect(box) + (left, 54, left, 54)
                            if change.kind == "visual":
                                page.draw_rect(r, color=tint, width=1.4)
                            else:
                                page.draw_rect(r, color=None, fill=tint, fill_opacity=0.28)
        with MUPDF_LOCK:
            out.subset_fonts()
            return out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
