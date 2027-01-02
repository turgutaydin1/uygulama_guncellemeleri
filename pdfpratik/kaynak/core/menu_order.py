"""Kullanıcının menü düzeni: yalnızca sıra değişir, hiçbir düğme kaybolmaz."""
from __future__ import annotations

from typing import Iterable, Sequence


def arranged(default: Sequence[str], saved: object) -> list[str]:
    """Kayıtlı sıra. Artık olmayan düğme atlanır; yeni sürümle gelen düğme, ilk düzendeki komşusunun yanına girer."""
    wanted: Iterable = saved if isinstance(saved, (list, tuple)) else ()
    out = list(dict.fromkeys(k for k in wanted if isinstance(k, str) and k in default))
    if not out:
        return list(default)
    for n, key in enumerate(default):
        if key not in out:
            before = next((k for k in reversed(default[:n]) if k in out), None)
            out.insert(out.index(before) + 1 if before else 0, key)
    return out


def moved(order: Sequence[str], key: str, before: str | None) -> list[str]:
    """`key`, `before`'un hemen önüne geçer; None ise sona."""
    rest = [k for k in order if k != key]
    rest.insert(rest.index(before) if before in rest else len(rest), key)
    return rest
