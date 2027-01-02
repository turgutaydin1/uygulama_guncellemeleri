"""Dil dosyaları eksiksiz mi, Arapça yazı PDF'e doğru diziliyor mu, arayüzde çevrilmeyi bekleyen yazı kaldı mı?"""
import ast
import re
from pathlib import Path

import pytest

from core.arabic import visual
from core.lang import LANGUAGES
from tools.ceviri import missing, problems

ROOT = Path(__file__).resolve().parent.parent
CODES = [lang.code for lang in LANGUAGES if lang.code != "tr"]


@pytest.mark.parametrize("code", CODES)
def test_language_is_complete(code):
    assert not missing(code)
    assert not problems(code)


def test_arabic_is_joined_and_right_to_left():
    assert visual("\u0645\u0633\u0648\u062f\u0629") == "\ufe93\ufea9\ufeee\ufeb4\ufee3"  # taslak
    assert visual("\u0644\u0627") == "\ufefb"  # lam-elif tek harf
    assert visual("\u0635\u0641\u062d\u0629 12.05.2026").startswith("12.05.2026 ")


def test_other_writing_is_untouched():
    for text in ("Türkçe yazı (12)", "", "Страница 3", "¿Dónde?"):
        assert visual(text) == text


def test_no_button_text_is_left_unmarked():
    """Düğme, etiket ve ipucu çağrılarındaki çıplak metin: çevirisi hiç olmayacak yazı."""
    calls = {"QLabel", "QCheckBox", "QRadioButton", "Button", "BigButton", "RowButton", "IconButton", "setText", "setToolTip",
             "setWindowTitle", "setPlaceholderText", "addItem", "addRow", "notify", "ask", "run_busy", "show_error"}
    allowed = {"PDFPratik", "DPI"}
    found = []
    for path in sorted((ROOT / "ui").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", getattr(node.func, "attr", "")) not in calls:
                continue
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and re.match(r"\s*[A-ZÇĞİÖŞÜ][a-zçğıöşü]", arg.value):
                    if not arg.value.endswith("Button") and arg.value not in allowed:
                        found.append(f"{path.name}:{node.lineno} {arg.value!r}")
    assert not found
