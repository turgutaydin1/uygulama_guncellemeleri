"""PDF'e yazılacak Arapça (ve İbranice) yazıyı göründüğü gibi dizer: harfler bitişir, satır sağdan sola akar.

PDF'e yazan kütüphane harfleri tek tek ve soldan sağa koyar. Ekrandaki yazı kutusu bunu kendisi yapar;
dosyaya yazarken burası gerekir. İçinde bu harflerden olmayan yazıya dokunulmaz.
"""
from __future__ import annotations

import re
import unicodedata

_RTL = re.compile(r"[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]")
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")
_RUNS = re.compile(r"[0-9\u0660-\u0669\u06F0-\u06F9]+(?:[.,:/\-][0-9\u0660-\u0669\u06F0-\u06F9]+)*%?|.", re.S)


def _tables() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    forms, pairs = {}, {}
    for code in (*range(0xFB50, 0xFC00), *range(0xFE80, 0xFEFD)):
        parts = unicodedata.decomposition(chr(code)).split()
        if len(parts) < 2 or parts[0] not in ("<isolated>", "<final>", "<initial>", "<medial>"):
            continue
        letters = "".join(chr(int(p, 16)) for p in parts[1:])
        (forms if len(letters) == 1 else pairs).setdefault(letters, {})[parts[0][1:-1]] = chr(code)
    return forms, pairs


_FORMS, _PAIRS = _tables()


def _shape(text: str) -> list[str]:
    """Harfleri bitişik biçimlerine çevirir; üstteki işaretler harfiyle aynı parçada kalır."""
    cells: list[list[str]] = []  # [harf, işaretler]
    for c in text:
        if cells and unicodedata.category(c) == "Mn":
            cells[-1][1] += c
        elif cells and not cells[-1][1] and cells[-1][0] + c in _PAIRS:
            cells[-1][0] += c  # lam-elif tek harf gibi yazılır
        else:
            cells.append([c, ""])

    def table(letter):
        return _FORMS.get(letter) or _PAIRS.get(letter) or {}

    def forward(letter):  # kendinden sonrakine bağlanır mı
        return letter == "\u0640" or "initial" in table(letter)

    def backward(letter):  # kendinden öncekine bağlanır mı
        return letter == "\u0640" or "final" in table(letter)

    out = []
    for i, (letter, marks) in enumerate(cells):
        before = i > 0 and forward(cells[i - 1][0]) and backward(letter)
        after = i + 1 < len(cells) and forward(letter) and backward(cells[i + 1][0])
        form = "medial" if before and after else "final" if before else "initial" if after else "isolated"
        out.append(table(letter).get(form, letter) + marks)
    return out


def visual(text: str) -> str:
    """Tek satırın soldan sağa çizilecek hali."""
    if not _RTL.search(text):
        return text
    text = re.sub("[\u200e\u200f\u2066-\u2069]", "", text)
    runs: list[list[str]] = []  # [yön, yazı]; yön: R, L, N (rakam), boş (boşluk, noktalama)
    for part in _RUNS.findall(text):
        if part[0].isdigit():
            way = "N"
        elif _RTL.match(part) or (unicodedata.category(part) == "Mn" and runs and runs[-1][0] == "R"):
            way = "R"
        else:
            way = "L" if part.isalpha() else ""
        if runs and runs[-1][0] == way and way != "N":
            runs[-1][1] += part
        else:
            runs.append([way, part])
    base = next(r[0] for r in runs if r[0] in "RL" and r[0])
    strong = base
    for run in runs:  # Latin kelimenin ardındaki rakam ona aittir: "A4"
        if run[0] == "N":
            run[0] = "L" if strong == "L" else "N"
        elif run[0]:
            strong = run[0]
    for i, run in enumerate(runs):
        if not run[0]:
            left = next((r[0] for r in reversed(runs[:i]) if r[0]), base)
            right = next((r[0] for r in runs[i + 1:] if r[0]), base)
            left, right = ("R" if w == "N" else w for w in (left, right))
            run[0] = left if left == right else base
    joined: list[list[str]] = []
    for way, part in runs:
        if joined and joined[-1][0] == way and way != "N":
            joined[-1][1] += part
        else:
            joined.append([way, part])

    def drawn(way, part):
        return "".join(c.translate(_MIRROR) for c in reversed(_shape(part))) if way == "R" else part

    if base == "R":
        return "".join(drawn(*r) for r in reversed(joined))
    out, hold = [], []  # soldan sağa cümlenin içindeki Arapça bölüm kendi içinde ters dizilir
    for run in joined:
        if run[0] == "L":
            out += [drawn(*r) for r in reversed(hold)] + [run[1]]
            hold = []
        else:
            hold.append(run)
    return "".join(out + [drawn(*r) for r in reversed(hold)])
