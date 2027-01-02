"""Bul ve Değiştir: bir kelimeyi bütün belgede bulur, yerine yenisini aynı yazı tipi, boy ve renkle yazar."""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from typing import Callable, Sequence

import pymupdf
from PySide6.QtCore import QPointF, QRectF

from core.backdrop import marked
from core import editor_engine as ee, scan_text
from core.pdf_document import MUPDF_LOCK, PageRef
from core.search import tr_lower, tr_upper

LETTER = r"[^\W_]"
SMALLEST = 0.7  # yeni kelime uzunsa yazı en çok bu orana kadar küçülür


@dataclass(frozen=True)
class Spot:
    """Taranmış sayfada değişecek kelimeler. `head` ve `tail`: ilk kelimenin başında, sonuncunun sonunda kalan harfler."""
    page: scan_text.ScanPage
    words: tuple
    head: str
    tail: str


@dataclass(frozen=True)
class Hit:
    uid: int
    page: int       # belgedeki sırası
    first: int      # PageText harf sırası
    last: int
    before: str
    text: str
    after: str
    turned: bool = False  # yan duran yazı: değiştirilemez
    spot: Spot | None = None
    near: bool = False    # taramada tam okunamamış, benzeyen kelime


def _rows(text: ee.PageText) -> tuple[str, list[int]]:
    """Sayfanın yazısı ve her harfinin PageText'teki sırası. Aynı satırdaki parçalar boşlukla birleşir."""
    out, at, last = [], [], None
    for line in text.lines:
        box = text._line_box(line)
        if last is not None:
            same = abs(last.center().y() - box.center().y()) < min(last.height(), box.height()) * 0.5 and box.left() >= last.right() - 2
            out.append(" " if same else "\n")
            at.append(-1)
        for i in range(line.first, line.last + 1):
            c = text.chars[i].c
            out.append(c if len(c) == 1 else c[:1] or " ")
            at.append(i)
        last = box
    return "".join(out).replace("\u00a0", " "), at


_FOLD = str.maketrans("ıîâûêşçğöü’‘`´", "iiauescgou''''")


def fold(text: str, case: bool = False) -> str:
    """Taramada karışan harfleri eşitler: ı ile i, ş ile s… Uzunluk değişmez."""
    if not case:
        text = "".join(tr_lower(c)[:1] or c for c in text)
    return text.replace("İ", "I").translate(_FOLD)


def _pattern(needle: str, case: bool, whole: bool, scan: bool = False) -> re.Pattern:
    """`whole` değilse kelimenin ekli halleri de bulunur: Havalimanı, Havalimanında."""
    words = [re.escape(fold(w, case) if scan else w if case else tr_lower(w)) for w in needle.split()]
    return re.compile(f"(?<!{LETTER})" * bool(re.match(LETTER, needle.strip())) + " +".join(words) + f"(?!{LETTER})" * whole)


def cased(old: str, needle: str, new: str) -> str:
    """Bulunan yer aranandan farklı yazılmışsa (HAVALİMANI) yenisi de öyle yazılır (HAVAALANI)."""
    def style(text: str) -> str:
        letters = [c for c in text if c.isalpha()]
        if not letters:
            return ""
        if len(letters) > 1 and all(c == tr_upper(c) for c in letters):
            return "upper"
        return "capital" if letters[0] == tr_upper(letters[0]) else "lower"
    kind = style(old)
    if not new or kind == style(needle):
        return new
    if kind == "upper":
        return tr_upper(new)
    if style(new) == "upper":
        return new  # kısaltma
    return (tr_upper(new[0]) if kind == "capital" else tr_lower(new[0])) + new[1:]


def is_scan(ref: PageRef) -> bool:
    """Sayfanın çoğunu bir resim mi kaplıyor?"""
    with MUPDF_LOCK:
        view, index = ref.view
        page = view.doc[index]
        area = abs(page.rect)
        result = any(abs(pymupdf.Rect(i["bbox"]) & page.rect) > area * 0.5 and not marked(view.doc, i["xref"])
                     for i in page.get_image_info(xrefs=True))
        del page
    return result


def find(pages: Sequence[PageRef], needle: str, case: bool = False, whole: bool = False,
         report: Callable[[int, int], None] = lambda n, total: None) -> list[Hit]:
    if not needle.strip():
        return []
    scans = [ref for ref in pages if is_scan(ref)]
    read_scans([r for r in scans if not scan_text.known(r)], report)
    pattern, hits, scanned = _pattern(needle, case, whole), [], {r.uid for r in scans}
    for n, ref in enumerate(pages):
        page = ee.PageText(ref)
        text, at = _rows(page)
        seen = text if case else "".join(tr_lower(c)[:1] or c for c in text)
        for m in pattern.finditer(seen):
            a, b = m.start(), m.end() - 1
            line = page.line_of(at[a])
            if line.hidden and ref.uid in scanned:
                continue  # taramanın eski yazı katmanı güvenilmez, sayfa yeniden okundu
            start, end = text.rfind("\n", 0, a) + 1, text.find("\n", b)
            before, after = _around(text[start:a], text[b + 1:len(text) if end < 0 else end])
            hits.append(Hit(ref.uid, n, at[a], at[b], before, text[a:b + 1], after, line.direction != upright(ref)))
        if ref.uid in scanned:
            real = [page._line_box(ln) for ln in page.lines if not ln.hidden]
            hits += _in_scan(ref, n, needle, case, whole, real)
    return hits


def _around(before: str, after: str) -> tuple[str, str]:
    return ("…" if len(before) > 38 else "") + before[-38:], after[:38] + ("…" if len(after) > 38 else "")


def unread(pages: Sequence[PageRef]) -> list[PageRef]:
    return [ref for ref in pages if is_scan(ref) and not scan_text.known(ref)]


def read_scans(refs: list[PageRef], report) -> None:
    """Taranmış sayfaları okur; birkaç sayfa aynı anda işlenir."""
    if not refs:
        return
    stopped = getattr(report, "stopped", lambda: False)
    with ThreadPoolExecutor(max(1, min(3, (os.cpu_count() or 2) // 2))) as pool:
        jobs = [pool.submit(scan_text.read, ref, stopped) for ref in refs]
        try:
            for n, job in enumerate(as_completed(jobs), 1):
                job.result()
                report(n, len(refs))
        except BaseException:
            for job in jobs:
                job.cancel()
            raise


def _in_scan(ref: PageRef, n: int, needle: str, case: bool, whole: bool, real: list) -> list[Hit]:
    page, m = scan_text.read(ref), ee.Mapper(ref, 1)
    taken = [m.to_screen(r) for r in real]  # taramanın üstüne sonradan yazılmış gerçek yazı ayrıca bulunur
    rows: dict[int, list] = {}
    for w in page.words:
        middle = QPointF((w.x0 + w.x1) / 2, (w.top + w.bottom) / 2)
        if not any(r.contains(middle) for r in taken):
            rows.setdefault(w.line, []).append(w)
    pattern, wanted, hits = _pattern(needle, case, whole, True), fold(needle.strip(), case), []
    for row in rows.values():
        text, owner = "", []
        for k, w in enumerate(row):
            text += (" " if k else "") + w.text
            owner += [-1] * bool(k) + [k] * len(w.text)
        found = [(f.start(), f.end(), False) for f in pattern.finditer(fold(text, case))]
        if len(wanted) > 5 and " " not in wanted:
            for f in re.finditer(LETTER + "+", text):  # bir harfi yanlış okunmuş olabilir: sorulur
                if not any(a < f.end() and f.start() < b for a, b, _ in found) and _one_off(fold(f.group(), case), wanted):
                    found.append((f.start(), f.end(), True))
        for a, b, near in sorted(found):
            i, j = owner[a], owner[b - 1]
            head = text[owner.index(i):a]
            tail = text[b:len(owner) - owner[::-1].index(j)]
            hits.append(Hit(ref.uid, n, a, b, _around(text[:a], "")[0], text[a:b], _around("", text[b:])[1],
                            spot=Spot(page, tuple(row[i:j + 1]), head, tail), near=near))
    return hits


def _one_off(a: str, b: str) -> bool:
    """İki kelime arasında en çok bir harf fark var mı?"""
    if abs(len(a) - len(b)) > 1 or a == b:
        return a == b
    k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[k + 1:] == b[k + 1:] or a[k:] == b[k + 1:] or a[k + 1:] == b[k:]


def upright(ref: PageRef) -> tuple[int, int]:
    return {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[ref.rotation]


def edits_for(ref: PageRef, hits: Sequence[Hit], new: str, needle: str = "") -> tuple:
    """Bu sayfadaki eşleşmeleri değiştiren düzenlemeler. `needle` verilirse büyük küçük harf bulunan yere uydurulur."""
    def text_for(hit: Hit) -> str:
        return cased(hit.text, needle, new) if needle else new
    page, m = ee.PageText(ref), ee.Mapper(ref, 1)
    limit = max((m.to_screen(page._line_box(ln)).right() for ln in page.lines if ln.direction == upright(ref)), default=0)
    out = _scan_edits(ref, m, [h for h in hits if h.spot], text_for)
    left = sorted((h for h in hits if not h.turned and not h.spot), key=lambda h: h.first)
    while left:
        hit = left.pop(0)
        line = page.line_of(hit.first)
        if line.hidden or hit.last > line.last:
            out += _only_word(ref, page, m, hit, text_for(hit), limit)
            continue
        row = [hit]
        while left and left[0].last <= line.last:
            row.append(left.pop(0))
        out += (_mixed_line if line.runs else _rest_of_line)(ref, page, m, line, row, text_for, limit)
    return tuple(out)


def _style(ref: PageRef, line: ee.Line, text: str) -> ee.TextEdit:
    low = line.font.lower()
    return ee.TextEdit(0, 0, text, ee.closest_family(line.font, line.flags), round(line.size, 2), line.color,
                       bool(line.flags & 16) or "bold" in low, bool(line.flags & 2) or "italic" in low or "oblique" in low,
                       angle=ref.rotation)


def _put(page, m, line, first: int, edit: ee.TextEdit) -> ee.TextEdit:
    start, base = m.to_screen(page.chars[first].box), m.to_screen(QPointF(*line.origin))
    at = m.to_page(QPointF(start.left(), base.y() - edit.baseline))
    return replace(edit, x=at.x(), y=at.y())


def _fit(edit: ee.TextEdit, room: float, smallest: float = SMALLEST) -> ee.TextEdit:
    wide = edit.layout()[1]
    if wide > room > 0:
        edit = replace(edit, size=round(edit.size * max(smallest, room / wide), 2))
    return edit


def _rest_of_line(ref, page, m, line, row, text_for, limit: float) -> list:
    """Satırın geri kalanı yeni kelimenin arkasından kayar. Uzunluk aynıysa yalnızca kelime değişir."""
    news = [text_for(h) for h in row]
    new, edit = any(news), _style(ref, line, news[0])
    wide = sum(m.to_screen(page.boxes(h.first, h.last)[0][1]).width() for h in row)
    change = sum(replace(edit, text=t).layout()[1] for t in news if t) - wide
    tail = "".join(c.c for c in page.chars[row[-1].last + 1:line.last + 1]).strip()
    if abs(change) < line.size * 0.12 * len(row) and new or not tail and len(row) == 1:
        out = []
        for h, text in zip(row, news):
            out.append(ee.erase_text(ref, page, h.first, h.last))
            if text:
                start = m.to_screen(page.chars[h.first].box).left()
                out.append(_put(page, m, line, h.first, _fit(replace(edit, text=text), max(limit - start, wide / len(row)))))
        return out
    text, at = "", row[0].first
    for h, fresh in zip(row, news):
        text += "".join(c.c for c in page.chars[at:h.first]) + fresh
        at = h.last + 1
    text += "".join(c.c for c in page.chars[at:line.last + 1])
    text = text.rstrip()
    out = [ee.erase_text(ref, page, row[0].first, line.last)]
    if not new:
        text = re.sub(r"  +", " ", text)
        if text.startswith(" ") and (row[0].first == line.first or page.chars[row[0].first - 1].c.isspace()):
            text = text[1:]
    if text.strip():
        start = m.to_screen(page.chars[row[0].first].box).left()
        out.append(_put(page, m, line, row[0].first, _fit(replace(edit, text=text), limit - start + 1)))
    return out


def _mixed_line(ref, page, m, line, row, text_for, limit: float) -> list:
    """Satırda kalın, renkli gibi ayrı biçimler varsa her parça kendi biçimiyle yeniden dizilir."""
    first, news = row[0].first, {h: text_for(h) for h in row}
    parts = []
    for run in line.runs:
        text, i = "", max(run.first, first)
        while i <= run.last:
            hit = next((h for h in row if h.first <= i <= h.last), None)
            if hit is None:
                text += page.chars[i].c
            elif i == hit.first:  # kelime iki biçime bölünmüşse ilkininki kalır
                text += news[hit]
            i += 1
        if text:
            parts.append((run, text))
    if not any(news.values()) and parts and parts[0][1].startswith(" "):
        parts[0] = (parts[0][0], parts[0][1][1:])
    start = m.to_screen(page.chars[first].box).left()

    def place(k: float) -> tuple[float, list]:
        x, out = start, []
        for run, text in parts:
            size, body = run.size * k, text.strip()
            x += (len(text) - len(text.lstrip())) * size * 0.278
            if body:
                edit = replace(_style(ref, run, body), size=round(size, 2))
                base = m.to_screen(QPointF(*run.origin)).y()
                at = m.to_page(QPointF(x, base - edit.baseline))
                out.append(replace(edit, x=at.x(), y=at.y()))
                x += edit.layout()[1] + (len(text) - len(text.rstrip())) * size * 0.278
        return x - start, out
    wide, out = place(1)
    room = limit - start + 1
    if wide > room > 0:
        out = place(max(SMALLEST, room / wide))[1]
    return [ee.erase_text(ref, page, first, line.last), *out]


def _scan_edits(ref: PageRef, m: ee.Mapper, hits: list[Hit], text_for) -> list:
    """Taranmış kelime bütün olarak silinir, yerine aynı görünümde yazılır; ekleri ve noktalaması korunur."""
    out, groups, boxes = [], {}, []
    for h in hits:  # aynı kelimede birden çok yer olabilir
        groups.setdefault(id(h.spot.words[0]), []).append(h)
    for same in groups.values():
        hit = same[0]
        page, words = hit.spot.page, hit.spot.words
        text, at = "", 0
        for h in same:
            text += h.spot.head[at:] + text_for(h)
            at = len(h.spot.head) + len(h.text)
        text += same[-1].spot.tail
        w, last = words[0], words[-1]
        area = QRectF(QPointF(w.x0 - 1, min(min(x.top, x.base - x.size * 0.93) for x in words) - 0.8), QPointF(last.x1 + 1, max(x.bottom for x in words) + 0.8))
        box = m.to_page(area).getCoords()
        boxes.append(box)
        if not text.strip():
            continue
        edit = ee.TextEdit(0, 0, text, page.family, round(w.size, 2), w.color, w.bold, False, angle=ref.rotation)
        after = [o.x0 for o in page.words if o.line == w.line and o.x0 > last.x1 - 1 and o not in words]
        room = (min(after) - w.size * 0.2 if after else max(page.right(), last.x1)) - w.x0
        edit = _fit(edit, room, 0.4)
        free = last.x1 - w.x0 - edit.layout()[1] if after else 0  # kısa kelimenin iki yanında eşit boşluk kalsın
        at = m.to_page(QPointF(w.x0 + max(0.0, free) / 2, w.base - edit.baseline))
        out.append(replace(edit, x=at.x(), y=at.y()))
    # Hepsi tek silme işlemi: sayfanın resmi her kelime için ayrı ayrı yeniden işlenmesin
    return [ee.RedactEdit(tuple(boxes), None, ee.clean_patches(ref, boxes)), *out] if boxes else []


def _only_word(ref, page, m, hit: Hit, new: str, limit: float) -> list:
    """Taranmış satırda yalnızca kelimenin yeri değişir; uzunsa yanındakine değmeyecek kadar küçülür."""
    line = page.line_of(hit.first)
    boxes = [m.to_screen(b) for _, b in page.boxes(hit.first, hit.last)]
    left, right = boxes[0].left(), boxes[-1].right()
    middle = boxes[0].center().y()
    near = [r.left() for i, c in enumerate(page.chars) if not hit.first <= i <= hit.last and not c.c.isspace()
            for r in [m.to_screen(c.box)] if r.left() > right - 1 and r.top() < middle < r.bottom()]
    room = min(near, default=max(limit, right)) - left - line.size * 0.15
    out = [ee.erase_text(ref, page, hit.first, hit.last)]
    if new:
        out.append(_put(page, m, line, hit.first, _fit(_style(ref, line, new), room, 0.4)))
    return out
