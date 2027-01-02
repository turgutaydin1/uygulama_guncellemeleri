"""Form kutusunda yazı ayarları, iki satır ve sayfa seçtirmeyen düğmeler."""
from dataclasses import replace

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from core import forms
from core.forms import FieldStyle
from core.pdf_document import Source
from tests.test_form_destek import drawn_form, pdf_bytes
from tests.test_faz3 import L, NONE, app, make, wait, win  # noqa: F401
from core import form_maker

ADDRESS = "Örnek Mahallesi Uzun Çınar Sokak No: 12 Daire 5 Çankaya / Ankara yanında park var"


def ready():
    source = Source(drawn_form(), "f.pdf")
    return Source(form_maker.make(source.refs(), source)[0], "g.pdf")


def test_long_text_wraps_and_never_gets_cut():
    from core.editor_engine import _font
    font = _font(FieldStyle().font_path)
    for size in (0, 30):  # elle verilen boy da taşırmaz
        got, lines = forms.layout(ADDRESS, font, 180, 18, size, False)
        assert len(lines) >= 2 and " ".join(lines) == ADDRESS
        assert len(lines) * got * 1.2 <= 18 and max(font.text_length(x, got) for x in lines) <= 176
    assert forms.layout("Kısa", font, 180, 18, 0, False)[1] == ["Kısa"]
    assert forms.layout("a" * 80, font, 100, 18, 0, False)[0] < 6  # boşluksuz uzun yazı da sığar


def test_style_is_saved_and_survives_reopening():
    source = ready()
    ref = source.refs()[0]
    first, second = forms.fields_of(source, 0)[:2]
    look = FieldStyle("Arial", 9.0, True, (0.8, 0.0, 0.0))
    ref = replace(ref, edits=forms.changes([ref], ref, first, ADDRESS)[ref.uid])
    ref = replace(ref, edits=forms.restyle([ref], ref, first, look)[ref.uid], look=10 ** 9 + 91)
    assert forms.style_of(ref, first) == look and forms.style_of(ref, second) == second.style
    data = pdf_bytes([ref], source)
    spans = [s for b in pymupdf.open(stream=data)[0].get_text("dict")["blocks"] for ln in b.get("lines", ()) for s in ln["spans"]
             if "Mahallesi" in s["text"]]
    assert spans and spans[0]["color"] == 0xCC0000 and "Bold" in spans[0]["font"] and spans[0]["size"] < 9.1
    again = Source(data, "h.pdf")
    back = forms.fields_of(again, 0)[0]
    assert back.value == ADDRESS and back.style.bold and back.style.size == 9 and round(back.style.color[0], 1) == 0.8
    # yeniden açılıp değiştirilince görünüş kalır, yeni harfler de yazılır
    page = again.refs()[0]
    page = replace(page, edits=forms.changes([page], page, back, "ŞÜKRÜ Öğüt")[page.uid], look=10 ** 9 + 92)
    out = pymupdf.open(stream=pdf_bytes([page], again))[0]
    spans = [s for b in out.get_text("dict")["blocks"] for ln in b.get("lines", ()) for s in ln["spans"] if "ŞÜKRÜ Öğüt" in s["text"]]
    assert spans and "Bold" in spans[0]["font"]


def test_form_bar(win, tmp_path):  # noqa: F811
    path = tmp_path / "F.pdf"
    path.write_bytes(ready().data)
    win.open_paths([str(path)])
    wait(80)
    reader = win.view.reader
    c, layer, bar = reader.canvas, reader.canvas.form, reader.form_bar
    uid = c.document.pages[0].uid
    fields = [f for f in layer.fields(uid) if f.styled]
    assert bar.isHidden()

    def click(f):
        QTest.mouseClick(c.viewport(), L, NONE, layer._rect(uid, f).center().toPoint())
    before = c._page_rect(0)
    click(fields[0])
    assert bar.isVisible() and c._page_rect(0) == before  # sayfa yerinden oynamaz
    QTest.keyClicks(layer.editor, "Ali")
    QTest.keyClick(layer.editor, Qt.Key.Key_Return)  # Enter alt satıra iner
    QTest.keyClicks(layer.editor, "Veli")
    editor, size = layer.editor, layer.look()[1]
    bar.smaller.click()
    bar.bold.click()
    bar.colors.buttons[1].click()
    assert layer.editor is editor and editor.toPlainText() == "Ali\nVeli"  # yazı kutusu açık kalır
    style, now = layer.look()
    assert now < size and style.bold and style.color[0] > 0.8
    for _ in range(40):
        bar.bigger.click()
    big = layer.look()
    assert big[1] <= (fields[0].box[3] - fields[0].box[1]) / 2.4 + 0.3  # kutudan büyük olmaz
    bar.auto.click()
    assert layer.look()[0].size == 0
    bar.every.click()
    ref = c.document.page(uid)
    assert all(forms.style_of(ref, f).bold for f in fields)
    reader.flush()
    assert forms.values_of(c.document.page(uid))[fields[0].index] == "Ali\nVeli"
    c.form.press(c._page_rect(0).bottomRight())
    assert bar.isHidden()


def test_buttons_work_without_picking(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "Tek.pdf", 1)])
    document = win.view.document
    win.big["page-rotate"].click()
    assert document.pages[0].rotation == 90 and win.view.mode == "read"
    win.open_paths([make(tmp_path / "Cok.pdf", 5)])
    wait(60)
    view, document = win.view, win.view.document
    uids = [p.uid for p in document.pages]
    view.reader.canvas.go_to(2)
    wait(60)
    win.big["page-rotate"].click()
    assert [p.rotation for p in document.pages] == [0, 0, 90, 0, 0] and view.mode == "read"
    assert view.reader.canvas.current_page() == 2  # döndürünce başka sayfaya kaymaz
    win.big["page-duplicate"].click()
    assert len(document.pages) == 6 and document.pages[2].uid == uids[2]
    document.undo()
    win.big["page-delete"].click()
    assert uids[2] not in [p.uid for p in document.pages] and len(document.pages) == 4
    document.undo()
    win.set_mode("edit")
    c = view.desk.canvas
    assert len(c.selected) == 1 and not c.chosen
    assert view.desk.insert_position() == 5  # kendiliğinden seçili sayfa, eklenecek yeri değiştirmez
    c.set_selection(())
    win.big["page-delete"].click()
    assert len(document.pages) == 5 and len(c.selected) == 1  # önce hangisi olduğu görünür
    win.big["page-delete"].click()
    assert len(document.pages) == 4 and len(c.selected) == 1
