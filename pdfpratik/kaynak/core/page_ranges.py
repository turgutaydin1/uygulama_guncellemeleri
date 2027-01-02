"""“1-3, 5” biçimindeki sayfa aralıkları."""
from __future__ import annotations

import re


def parse_parts(text: str, count: int) -> list[list[int]] | None:
    """“1-3, 4-10” -> her virgül arası ayrı bir parça."""
    parts = [parse_ranges(piece, count) for piece in text.replace(";", ",").strip().rstrip(",").split(",")]
    return None if any(p is None for p in parts) else parts


def parse_ranges(text: str, count: int) -> list[int] | None:
    """0'dan başlayan sayfa sıraları; yazım yanlışsa veya belge dışındaysa None."""
    result: list[int] = []
    for part in text.replace(";", ",").split(","):
        match = re.fullmatch(r"\s*(\d+)\s*(?:[-–]\s*(\d+)\s*)?", part)
        if not match:
            return None
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            return None
        result += [i for i in range(first - 1, last) if i not in result]
    return result or None
