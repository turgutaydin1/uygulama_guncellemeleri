"""Taranmış sayfadaki yazının gerçek yeri ve görünümü.

Metin tanıma kelimenin ne olduğunu ve soldan sağa yerini iyi bilir; tam yüksekliğini, yazı tipini ve kalınlığını bilmez.
Bunlar sayfanın görüntüsündeki harflere bakılarak ölçülür. Bütün yerler ekran puntosudur (sayfa göründüğü gibi dururken).
"""
from __future__ import annotations

import io
import threading
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from functools import lru_cache

import numpy

from core import editor_engine as ee
from core.pdf_document import PageRef

K = 300 / 72  # görüntüdeki nokta / punto
FAMILIES = ("Times New Roman", "Arial", "Calibri", "Tahoma", "Verdana", "Courier New")
_cache: OrderedDict[tuple, "ScanPage"] = OrderedDict()
_lock = threading.Lock()


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float      # harflerin gerçek üstü ve altı
    bottom: float
    line: int
    base: float = 0.0
    size: float = 0.0
    seen: bool = False  # görüntüde bulundu mu
    bold: bool = False
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class ScanPage:
    words: list[Word]
    ink: numpy.ndarray | None = None  # harf noktaları; ölçme bitince bırakılır
    family: str = "Times New Roman"

    def crop(self, w: Word) -> numpy.ndarray:
        return self.ink[round(w.top * K):round(w.bottom * K), round(w.x0 * K):round(w.x1 * K)]

    def right(self) -> float:
        """Yazının dayandığı sağ kenar."""
        edges = sorted(w.x1 for w in self.words)
        return edges[int(len(edges) * 0.98)] if edges else 0.0


def read(ref: PageRef, stopped=lambda: False) -> ScanPage:
    """Sayfayı okur; aynı görünüm için sonuç saklanır."""
    key = (ref.uid, ref.look, ref.rotation, ref.source.id, ref.index)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    from PIL import Image

    from core.ocr import raw_words
    found, picture = raw_words(ref, stopped)
    image = numpy.array(Image.open(io.BytesIO(picture)).convert("RGB"))
    page = _measure(found, image)
    with _lock:
        _cache[key] = page
        while len(_cache) > 3000:
            _cache.popitem(last=False)
    return page


def known(ref: PageRef) -> bool:
    with _lock:
        return (ref.uid, ref.look, ref.rotation, ref.source.id, ref.index) in _cache


# ------------------------------------------------------------------ ölçme

def _measure(found: list, image: numpy.ndarray) -> ScanPage:
    import cv2
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    ink = cv2.adaptiveThreshold(cv2.GaussianBlur(gray, (3, 3), 0), 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 75, 18)
    _, _, stats, centers = cv2.connectedComponentsWithStats(ink, connectivity=8)
    boxes = numpy.column_stack([stats[1:, 0], stats[1:, 1], stats[1:, 0] + stats[1:, 2], stats[1:, 1] + stats[1:, 3], stats[1:, 4]])
    keep = (boxes[:, 4] >= 6) & (boxes[:, 3] - boxes[:, 1] < 1.2 * 300) & (boxes[:, 2] - boxes[:, 0] < 4 * 300)
    boxes, centers = boxes[keep], centers[1:][keep]
    words = [_place(entry, boxes, centers) for entry in found]
    page = ScanPage(words, ink.astype(bool))
    page.family = _family(page)
    lines = defaultdict(list)
    for w in words:
        if w.seen:
            lines[w.line].append(w)
    _thickness(page, lines, gray)
    for w in words:
        w.size = _size(w, page.family)
    for row in lines.values():  # aynı satırdaki benzer boylar ve tabanlar birbirini düzeltir
        long = [w.size for w in row if len(w.text) > 2] or [w.size for w in row]
        size = float(numpy.median(long))
        for w in row:
            if abs(w.size - size) < size * 0.15 or len(w.text) < 3:
                w.size = size
            w.base = w.bottom - _extent(w.text, page.family)[1] * w.size
        for w in row:
            near = [o.base for o in row if abs(o.base - w.base) < size * 0.2 and abs(o.x0 - w.x0) < 150]
            w.base = float(numpy.median(near))
    for w in words:
        w.color = _color(w, page.ink, image)
    page.ink = None  # 300 dpi görüntü bellekte kalmasın
    return page


def _color(w: Word, ink: numpy.ndarray, image: numpy.ndarray) -> tuple[float, float, float]:
    y0, y1, x0, x1 = round(w.top * K), round(w.bottom * K), round(w.x0 * K), round(w.x1 * K)
    spots = image[y0:y1, x0:x1][ink[y0:y1, x0:x1]]
    if not len(spots):
        return 0.0, 0.0, 0.0
    light = spots.sum(axis=1)
    dark = spots[light <= numpy.percentile(light, 6)]
    return tuple(float(v) / 255 for v in numpy.median(dark, axis=0))


def _size(w: Word, family: str) -> float:
    """Punto, kelimenin genişliğinden bulunur: taramadaki bulanıklık yüksekliği çok, genişliği az değiştirir."""
    return max(3.0, (w.x1 - w.x0 - 0.3) / (_face(family, w.bold, False).getlength(w.text) / 200 or 1))


def _thickness(page: ScanPage, lines: dict, gray: numpy.ndarray) -> None:
    """Kalın yazıyı bulur: kelimenin toplam koyuluğu, normal yazılsaydı kaplayacağı alanla karşılaştırılır."""
    level, paper = {}, float(numpy.median(gray))
    for w in page.words:
        if w.seen and len(w.text) > 2:
            y0, y1, x0, x1 = (max(0, round(v * K)) for v in (w.top - 1, w.bottom + 1, w.x0 - 1, w.x1 + 1))
            dark = numpy.clip(paper - gray[y0:y1, x0:x1].astype(numpy.float32) - 8, 0, None).sum() / paper / K ** 2
            level[id(w)] = float(numpy.log(max(dark, 0.01) / max(0.01, _area(w.text, page.family) * _size(w, page.family) ** 2)))
    if not level:
        return
    usual = float(numpy.median(list(level.values())))
    if usual > 0.2:
        usual -= 0.2  # sayfanın çoğu kalın
    for row in lines.values():
        known = [level[id(w)] - usual for w in row if id(w) in level]
        whole = bool(known) and float(numpy.median(known)) > 0.08
        for w in row:
            w.bold = whole and level.get(id(w), 9) - usual > 0.03 or level.get(id(w), -9) - usual > 0.14


@lru_cache(maxsize=4096)
def _area(text: str, family: str) -> float:
    from PIL import Image, ImageDraw
    face = _face(family, False, False)
    x0, y0, x1, y1 = face.getbbox(text, anchor="ls")
    canvas = Image.new("L", (max(1, x1 - x0), max(1, y1 - y0)))
    ImageDraw.Draw(canvas).text((-x0, -y0), text, font=face, fill=255, anchor="ls")
    return float(numpy.asarray(canvas).sum()) / 255 / 200 ** 2


def _place(entry, boxes, centers) -> Word:
    x, base, width, text, top, line = entry
    word = Word(text, x, x + width, top, base, line)
    x0, x1, y0, y1 = x * K, (x + width) * K, top * K, base * K
    inside = (centers[:, 0] > x0 - 3) & (centers[:, 0] < x1 + 3) & (centers[:, 1] > y0 - 6) & (centers[:, 1] < y1 + 6)
    near = boxes[inside]
    if not len(near):
        return word
    heights = near[:, 3] - near[:, 1]
    tall = float(numpy.percentile(heights, 75))
    main = near[heights > tall * 0.5]
    main = main[numpy.argsort(main[:, 1] + main[:, 3])]
    groups, last = [], None
    for b in main:  # satır kutusu komşu satıra da taşabilir: harfler sıralara ayrılır
        middle = (b[1] + b[3]) / 2
        if last is None or middle - last > tall * 0.7:
            groups.append([])
        groups[-1].append(b)
        last = middle
    best = min((numpy.array(g) for g in groups), key=lambda g: abs(g[:, 0].min() - x0) + abs(g[:, 2].max() - x1) +
               0.2 * abs((g[:, 1].min() + g[:, 3].max()) / 2 - (y0 + y1) / 2))
    a, b = best[:, 1].min(), best[:, 3].max()
    small = near[(heights <= tall * 0.5) & (near[:, 1] > a - tall * 0.5) & (near[:, 3] < b + tall * 0.4)]
    every = numpy.concatenate([best, small])
    left, right = max(x0 - 6, every[:, 0].min()), min(x1 + 6, every[:, 2].max())
    if right - left < (x1 - x0) * 0.5:
        return word
    left, right, every = float(left), float(right), every.astype(float)
    word.x0, word.x1, word.top, word.bottom, word.seen = left / K, right / K, every[:, 1].min() / K, every[:, 3].max() / K, True
    return word


@lru_cache(maxsize=32)
def _face(family: str, bold: bool, italic: bool):
    from PIL import ImageFont
    return ImageFont.truetype(ee.font_file(family, bold, italic), 200)


def _extent(text: str, family: str) -> tuple[float, float]:
    """Yazının taban çizgisine göre üstü (eksi) ve altı, 1 punto için."""
    _, top, _, low = _face(family, False, False).getbbox(text, anchor="ls")
    return top / 200, low / 200


def _likeness(shape: numpy.ndarray, text: str, family: str, bold: bool, italic: bool) -> float:
    """Yazı bu yazı tipiyle yazılsaydı görüntüye ne kadar benzerdi?"""
    import cv2
    from PIL import Image, ImageDraw
    h, w = shape.shape
    if h < 6 or w < 6:
        return 0.0
    face = _face(family, bold, italic)
    x0, y0, x1, y1 = face.getbbox(text, anchor="ls")
    if x1 <= x0 or y1 <= y0:
        return 0.0
    canvas = Image.new("L", (x1 - x0, y1 - y0))
    ImageDraw.Draw(canvas).text((-x0, -y0), text, font=face, fill=255, anchor="ls")
    drawn = cv2.resize(numpy.asarray(canvas), (w, h), interpolation=cv2.INTER_AREA).astype(numpy.float32) / 255
    real = shape.astype(numpy.float32)
    a, b = drawn - drawn.mean(), real - real.mean()
    match = float((a * b).sum() / (numpy.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))
    stretch = abs((x1 - x0) / (y1 - y0) * h / w - 1)
    weight = abs(float(drawn.mean() - real.mean())) / max(0.05, float(real.mean()))
    return match - 1.5 * min(stretch, 0.6) - 0.5 * min(weight, 0.8)


def _family(page: ScanPage) -> str:
    """Bütün sayfanın yazı tipi: uzun kelimelerin çoğunluğu karar verir."""
    chosen = sorted((w for w in page.words if w.seen and len(w.text) > 4 and w.text.isalpha()), key=lambda w: -len(w.text))[:30]
    names = [f for f in FAMILIES if f in ee.font_families()] or [ee.font_families()[0]]
    if not chosen:
        return names[0]
    total = {f: sum(max(_likeness(page.crop(w), w.text, f, b, False) for b in (False, True)) for w in chosen) for f in names}
    return max(total, key=total.get)
