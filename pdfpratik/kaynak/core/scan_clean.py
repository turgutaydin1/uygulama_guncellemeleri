"""Taranan veya telefonla çekilen kâğıdı düzeltir: eğrilik, kenar, zemin, boş sayfa. Yalnızca görüntüyle çalışır."""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Optional, Sequence

import cv2
import numpy as np
from PIL import Image, ImageOps

from core.pdf_document import PdfError
from core.lang import T_

Corners = tuple[tuple[float, float], ...]  # sol üst, sağ üst, sağ alt, sol alt; 0-1 arası oran
A4 = 297 / 210
MAX_SIDE = 3600


@dataclass(frozen=True)
class Fixes:
    straighten: bool = True   # eğriliği düzelt
    trim: bool = True         # koyu kenarları kırp
    whiten: bool = True       # zemini beyazlat


def load(data) -> np.ndarray:
    """Dosya yolu veya baytlardan RGB dizi; telefonun yan çektiği fotoğraf doğrultulur."""
    try:
        with Image.open(io.BytesIO(data) if isinstance(data, bytes) else data) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((MAX_SIDE * 2, MAX_SIDE * 2))
            return np.asarray(im).copy()
    except Exception as exc:
        raise PdfError(T_("Resim açılamadı. iPhone'un HEIC fotoğrafıysa önce JPG olarak gönder.")) from exc


def encode(image: np.ndarray, quality: int = 88) -> bytes:
    out = io.BytesIO()
    Image.fromarray(image).save(out, "JPEG", quality=quality)
    return out.getvalue()


def turned(image: np.ndarray, angle: int) -> np.ndarray:
    return np.ascontiguousarray(np.rot90(image, -(angle // 90) % 4))


# ------------------------------------------------------------------ fotoğraftaki kâğıt

def find_corners(image: np.ndarray) -> Optional[Corners]:
    """Fotoğraftaki kâğıdın dört köşesi; bulunamazsa None."""
    h, w = image.shape[:2]
    k = 700 / max(h, w)
    small = cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB)
    light = cv2.GaussianBlur(lab[:, :, 0], (7, 7), 0)
    kernel = np.ones((9, 9), np.uint8)
    masks = []
    _, bright = cv2.threshold(light, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.append(cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((21, 21), np.uint8)))
    edges = cv2.Canny(light, 30, 90)
    masks.append(cv2.morphologyEx(cv2.dilate(edges, np.ones((3, 3), np.uint8)), cv2.MORPH_CLOSE, kernel))
    best, score = None, 0.0
    for mask in masks:
        for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            area = cv2.contourArea(contour)
            if area < 0.15 * sw * sh:
                continue
            hull = cv2.convexHull(contour)
            for part in (0.02, 0.035, 0.05, 0.08):
                quad = cv2.approxPolyDP(hull, part * cv2.arcLength(hull, True), True)
                if len(quad) == 4:
                    points = quad.reshape(4, 2).astype(float)
                    full = cv2.contourArea(quad)
                    fit = area / max(full, 1)
                    if _sound(points) and full * fit > score:
                        best, score = points, full * fit
                    break
    if best is None:
        return None
    best = _ordered(best)
    if score > 0.97 * sw * sh:
        return None  # kâğıt zaten bütün resmi kaplıyor
    best = best.mean(axis=0) + (best - best.mean(axis=0)) * 0.99  # masanın rengi kenarda kalmasın
    return tuple((float(np.clip(x / sw, 0, 1)), float(np.clip(y / sh, 0, 1))) for x, y in best)


def _ordered(points: np.ndarray) -> np.ndarray:
    total, diff = points.sum(axis=1), points[:, 0] - points[:, 1]
    return np.array([points[total.argmin()], points[diff.argmax()], points[total.argmax()], points[diff.argmin()]])


def _sound(points: np.ndarray) -> bool:
    """Dörtgenin köşeleri dik açıya makul ölçüde yakın mı?"""
    p = _ordered(points)
    if len({tuple(q) for q in p}) < 4:
        return False
    for i in range(4):
        a, b = p[i - 1] - p[i], p[(i + 1) % 4] - p[i]
        cos = abs(float(a @ b)) / max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-6)
        if cos > 0.55:
            return False
    return True


def _true_ratio(p: np.ndarray, side: float) -> Optional[float]:
    """Eğik çekilmiş kâğıdın gerçek boy / en oranı (perspektif geometrisi). Güvenilmezse None."""
    m1, m2, m4, m3 = (np.array([x, y, 1.0]) for x, y in p.astype(float))  # sol üst, sağ üst, sağ alt, sol alt
    try:
        k2 = np.cross(m1, m4) @ m3 / (np.cross(m2, m4) @ m3)
        k3 = np.cross(m1, m4) @ m2 / (np.cross(m3, m4) @ m2)
    except ZeroDivisionError:
        return None
    n2, n3 = k2 * m2 - m1, k3 * m3 - m1
    if max(abs(n2[2]), abs(n3[2])) < 1e-3:  # neredeyse dik çekilmiş: kenar uzunlukları yeter
        return None
    f2 = (0.75 * side) ** 2  # telefon kameralarının olağan açısı
    if min(abs(n2[2]), abs(n3[2])) > 0.05:  # iki yönde de eğikse açı fotoğraftan hesaplanır
        exact = -(n2[0] * n3[0] + n2[1] * n3[1]) / (n2[2] * n3[2])
        if (0.4 * side) ** 2 < exact < (4 * side) ** 2:
            f2 = exact
    weight = np.array([1 / f2, 1 / f2, 1.0])
    across, down = float((n2 * n2 * weight).sum()), float((n3 * n3 * weight).sum())
    if across <= 0 or down <= 0:
        return None
    ratio = math.sqrt(down / across)
    return ratio if 0.2 < ratio < 5 else None


def flatten(image: np.ndarray, corners: Corners) -> np.ndarray:
    """Dört köşesi verilen kâğıdı dik ve düz sayfaya çevirir. A4'e yakınsa tam A4 oranı kullanılır."""
    h, w = image.shape[:2]
    p = np.array([(x * w, y * h) for x, y in corners], np.float32)
    wide = max(np.linalg.norm(p[1] - p[0]), np.linalg.norm(p[2] - p[3]))
    high = max(np.linalg.norm(p[3] - p[0]), np.linalg.norm(p[2] - p[1]))
    ratio = _true_ratio(p - np.array([w / 2, h / 2]), max(w, h)) or high / max(wide, 1)
    for paper in (A4, 1 / A4):
        if abs(ratio / paper - 1) < 0.1:
            ratio = paper
    high = wide * ratio
    k = min(1.0, MAX_SIDE / max(wide, high))
    wide, high = max(20, round(wide * k)), max(20, round(high * k))
    target = np.array([(0, 0), (wide - 1, 0), (wide - 1, high - 1), (0, high - 1)], np.float32)
    return cv2.warpPerspective(image, cv2.getPerspectiveTransform(p, target), (wide, high), flags=cv2.INTER_AREA,
                               borderMode=cv2.BORDER_REPLICATE)


# ------------------------------------------------------------------ taranmış sayfa

def _ink(gray: np.ndarray) -> np.ndarray:
    """Yazı ve çizgiler 255, kâğıt 0. Gölge ve sararma yazı sayılmaz."""
    paper = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), 21)
    flat = 255 - cv2.absdiff(gray, paper)
    return np.where(flat < 205, 255, 0).astype(np.uint8)


def skew(image: np.ndarray) -> float:
    """Yazı satırlarının eğimi (derece, en çok ±12). Emin olunamazsa 0."""
    k = min(1.0, 1000 / max(image.shape[:2]))
    gray = cv2.cvtColor(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    ink = _ink(gray)
    edge = round(min(h, w) * 0.04)
    ink[:edge], ink[-edge:], ink[:, :edge], ink[:, -edge:] = 0, 0, 0, 0
    if np.count_nonzero(ink) < 0.0015 * ink.size:
        return 0.0
    ink = cv2.resize(ink, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA).astype(np.float32)
    h, w = ink.shape

    def sharp(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        rows = cv2.warpAffine(ink, matrix, (w, h), flags=cv2.INTER_LINEAR).sum(axis=1)
        return float(np.square(np.diff(rows)).sum())
    coarse = {a: sharp(a) for a in np.arange(-12, 12.1, 1.0)}
    at = max(coarse, key=coarse.get)
    for step in (0.25, 0.05):
        around = {a: sharp(a) for a in np.arange(at - 4 * step, at + 4.1 * step, step)}
        at = max(around, key=around.get)
    # Düz hali kadar iyiyse dokunma: resimli sayfada yanlış döndürme olmasın.
    return float(at) if abs(at) >= 0.15 and abs(at) < 12 and sharp(at) > sharp(0.0) * 1.08 else 0.0


def straighten(image: np.ndarray) -> np.ndarray:
    angle = skew(image)
    if not angle:
        return image
    h, w = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    border = np.median(image.reshape(-1, 3)[:: max(1, h * w // 20000)], axis=0)
    return cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=[float(v) for v in border])


def trim(image: np.ndarray) -> np.ndarray:
    """Kapağın bıraktığı koyu kenarları keser. Kâğıdın kendi boşluğuna dokunmaz."""
    k = min(1.0, 900 / max(image.shape[:2]))
    gray = cv2.cvtColor(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    paper = float(np.percentile(gray, 75))
    dark = gray < paper * 0.62

    def depth(lines: np.ndarray) -> int:
        """Kenardan başlayarak çoğu koyu olan şeridin kalınlığı."""
        limit, n = len(lines) // 6, 0
        while n < limit and lines[n].mean() > 0.55:
            n += 1
        return n
    top, bottom, left, right = depth(dark), depth(dark[::-1]), depth(dark.T), depth(dark.T[::-1])
    if not (top or bottom or left or right):
        return image
    pad = [n + 2 if n else 0 for n in (top, bottom, left, right)]
    t, b, l_, r = (math.ceil(n / k) for n in pad)
    big_h, big_w = image.shape[:2]
    return image[t:big_h - b, l_:big_w - r].copy()


def whiten(image: np.ndarray) -> np.ndarray:
    """Gölgeyi, sararmayı ve arka yüzün hafif izini giderir; renkli mühür ve imza kalır."""
    h, w = image.shape[:2]
    k = min(1.0, 500 / max(h, w))
    small = cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    size = max(9, round(max(small.shape[:2]) * 0.05) | 1)
    paper = cv2.dilate(small, np.ones((size, size), np.uint8))
    paper = cv2.medianBlur(paper, min(size | 1, 31)).astype(np.float32)
    # Renkli kutu, fotoğraf ve koyu alan zemin sayılmaz; oranın zemini çevresindeki kâğıttan tahmin edilir.
    usual = np.maximum(np.percentile(paper.reshape(-1, 3), 70, axis=0), 1)
    ratio = paper / usual
    plain = (ratio.max(axis=2) < ratio.min(axis=2) * 1.22 + 0.02) & (ratio.mean(axis=2) > 0.42)
    plain = cv2.erode(plain.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    if plain.mean() < 0.15:
        return image  # sayfanın çoğu resim: dokunma
    known, weight = paper * plain[..., None], plain
    filled, total = np.zeros_like(paper), np.zeros_like(plain)
    for sigma, trust in ((size / 3, 1.0), (size, 1e-2), (size * 4, 1e-4)):
        share = cv2.GaussianBlur(weight, (0, 0), sigma)
        filled += cv2.GaussianBlur(known, (0, 0), sigma) * trust
        total += share * trust
    paper = filled / np.maximum(total, 1e-9)[..., None]
    paper = np.where(total[..., None] > 1e-7, paper, usual).astype(np.float32)
    paper = cv2.resize(paper, (w, h), interpolation=cv2.INTER_LINEAR)
    out = image.astype(np.float32) / np.maximum(paper, 1.0) * 255.0
    out = (out - 18.0) * (255.0 / (238.0 - 18.0))
    return np.clip(out, 0, 255).astype(np.uint8)


def is_blank(image: np.ndarray) -> bool:
    """Üzerinde yazı veya şekil olmayan sayfa. Toz, delik ve arka yüzün izi yazı sayılmaz."""
    k = min(1.0, 900 / max(image.shape[:2]))
    gray = cv2.cvtColor(cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    gray = gray[round(h * 0.05):round(h * 0.95), round(w * 0.05):round(w * 0.95)]
    if float(np.median(gray)) < 110:
        return False  # koyu zeminli kapak
    ink = np.where(cv2.absdiff(gray, cv2.medianBlur(gray, 41)) > 38, 255, 0).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    marks = [s[cv2.CC_STAT_AREA] for s in stats[1:] if s[cv2.CC_STAT_AREA] >= 6]
    return sum(marks) < 0.00035 * ink.size and len(marks) < 14


def clean(image: np.ndarray, fixes: Fixes, corners: Optional[Corners] = None, angle: int = 0) -> np.ndarray:
    """Bütün düzeltmeler, doğru sırayla."""
    if corners:
        image = flatten(image, corners)
    elif fixes.trim:
        image = trim(image)
    if angle:
        image = turned(image, angle)
    if fixes.straighten:
        image = straighten(image)
    if fixes.whiten:
        image = whiten(image)
    return image


def interleave(fronts: Sequence, backs: Sequence, backs_reversed: bool = True) -> list:
    """Önce ön, sonra arka yüzler tarandıysa doğru sıra. Kâğıt destesi çevrilince arkalar sondan başlar."""
    backs = list(backs)[::-1] if backs_reversed else list(backs)
    out = []
    for n in range(max(len(fronts), len(backs))):
        out += list(fronts[n:n + 1]) + backs[n:n + 1]
    return out
