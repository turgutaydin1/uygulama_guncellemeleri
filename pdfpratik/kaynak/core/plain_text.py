"""Düz metin (.txt) dosyasını A4 PDF sayfalarına yazar."""
from __future__ import annotations

import pymupdf

from core.pdf_document import A4, MUPDF_LOCK

SIZE, LEAD, MARGIN = 11.0, 15.0, 56.0
WIDTH = A4[0] - 2 * MARGIN


def decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:  # eski Türkçe Not Defteri dosyaları
        return raw.decode("cp1254", "replace")


def wrap(text: str, font: pymupdf.Font) -> list[str]:
    widths: dict[str, float] = {}

    def width(part: str) -> float:
        for c in part:
            if c not in widths:
                widths[c] = font.text_length(c, SIZE)
        return sum(widths[c] for c in part)

    lines = []
    for paragraph in text.splitlines() or [""]:
        line, used = "", 0.0
        words = paragraph.expandtabs(4).split(" ")
        for n, word in enumerate(words):
            piece = word if n == 0 else " " + word
            size = width(piece)
            if used + size <= WIDTH:
                line, used = line + piece, used + size
                continue
            if line.strip():
                lines.append(line)
                piece, size = word, width(word)
                line, used = "", 0.0
            while size > WIDTH:  # satıra sığmayan tek kelime (uzun adres gibi)
                cut = 1
                while cut < len(piece) and width(piece[:cut + 1]) <= WIDTH:
                    cut += 1
                lines.append(piece[:cut])
                piece = piece[cut:]
                size = width(piece)
            line, used = piece, size
        lines.append(line)
    return lines


def to_pdf(raw: bytes) -> bytes:
    from core.editor_engine import _font, _subset, font_file

    text = "".join(c for c in decode(raw).replace("\f", "\n") if c in "\n\t\r" or c.isprintable())
    path = font_file("Arial", False, False)
    with MUPDF_LOCK:
        font = _font(path)
        lines = wrap(text, font)
        small = _subset(path, "".join(sorted(set(text)))) or font
        per_page = int((A4[1] - 2 * MARGIN) / LEAD)
        out = pymupdf.open()
        try:
            for start in range(0, len(lines), per_page):
                page = out.new_page(width=A4[0], height=A4[1])
                writer = pymupdf.TextWriter(page.rect)
                for n, line in enumerate(lines[start:start + per_page]):
                    if line.strip():
                        writer.append((MARGIN, MARGIN + SIZE + n * LEAD), line, font=small, fontsize=SIZE)
                writer.write_text(page)
            return out.tobytes(garbage=2, deflate=True)
        finally:
            out.close()
