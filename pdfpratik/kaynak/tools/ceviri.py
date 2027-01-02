"""Çeviri dosyalarını denetler: eksik metin, bozuk yer tutucu, fazlalık anahtar.

    python tools/ceviri.py durum          hangi dilde ne kadar bitti
    python tools/ceviri.py denetle en     bir dili ayrıntılı denetle
    python tools/ceviri.py kalan en 40    çevrilmemiş ilk 40 metni yaz
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.lang import LANGUAGES, LANG_DIR  # noqa: E402
from tools.metinler import keys  # noqa: E402

SLOT = re.compile(r"\{(\d+)[^}]*\}")


def table(code: str) -> dict[str, str]:
    path = LANG_DIR / f"{code}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(code: str, data: dict[str, str]) -> None:
    LANG_DIR.mkdir(parents=True, exist_ok=True)
    ordered = {k: data[k] for k in sorted(data)}
    (LANG_DIR / f"{code}.json").write_text(json.dumps(ordered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def problems(code: str) -> list[str]:
    """Çeviriyi bozacak hatalar."""
    wanted, found, out = set(keys()), table(code), []
    for turkish, other in found.items():
        if turkish not in wanted:
            out.append(f"artık kullanılmıyor: {turkish[:60]!r}")
        elif not str(other).strip():
            out.append(f"boş: {turkish[:60]!r}")
        elif set(SLOT.findall(turkish)) != set(SLOT.findall(str(other))):
            out.append(f"yer tutucu tutmuyor: {turkish[:60]!r} -> {str(other)[:60]!r}")
        elif turkish.endswith(" ") != str(other).endswith(" ") or turkish.startswith(" ") != str(other).startswith(" "):
            out.append(f"baş/son boşluk tutmuyor: {turkish[:50]!r} -> {str(other)[:50]!r}")
    return out


def missing(code: str) -> list[str]:
    found = table(code)
    return [k for k in keys() if k not in found or not str(found[k]).strip()]


def report() -> None:
    total = len(keys())
    print(f"{'dil':12}{'bitti':>8}{'kalan':>8}   hata")
    for language in LANGUAGES:
        if language.code == "tr":
            continue
        left, bad = missing(language.code), problems(language.code)
        print(f"{language.turkish:12}{total - len(left):>8}{len(left):>8}   {len(bad)}")
        for line in bad[:5]:
            print("     ", line)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "durum"
    if what == "durum":
        report()
    elif what == "denetle":
        for line in problems(sys.argv[2]):
            print(line)
        print(len(missing(sys.argv[2])), "metin çevrilmedi")
    elif what == "kalan":
        limit = int(sys.argv[3]) if len(sys.argv) > 3 else 40
        for k in missing(sys.argv[2])[:limit]:
            print(json.dumps(k, ensure_ascii=False))
