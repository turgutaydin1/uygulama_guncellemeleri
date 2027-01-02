"""Sağ tık menüsü, form, filigran, toplu işlem, yer imleri, kurtarma ve tarama."""
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import batch, bookmarks, forms, plain_text, recovery, scanner, security, settings, shell, stamp  # noqa: E402
from core.pdf_document import PasswordRequired, PdfDocument, load_source, write_pdf  # noqa: E402
from tests.test_ui import L, NONE, app, make, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402

T = pymupdf
ROOT = Path(__file__).resolve().parent.parent


def until(ready, ms=20000):
    for _ in range(ms // 30):
        if ready():
            return True
        wait(30)
    return False


# ---------------------------------------------------------------- form

def form_pdf(path, rotation=0):
    d = pymupdf.open()
    for n in range(2):
        p = d.new_page()

        def add(kind, name, box, **more):
            w = pymupdf.Widget()
            w.field_type, w.field_name, w.rect = kind, name, pymupdf.Rect(box)
            w.border_color, w.fill_color = (0.4, 0.4, 0.4), (0.95, 0.97, 1)
            for k, v in more.items():
                setattr(w, k, v)
            p.add_widget(w)
        add(T.PDF_WIDGET_TYPE_TEXT, f"ad{n}", (60, 100, 300, 122))
        add(T.PDF_WIDGET_TYPE_TEXT, f"adres{n}", (60, 140, 300, 200), field_flags=T.PDF_TX_FIELD_IS_MULTILINE)
        add(T.PDF_WIDGET_TYPE_CHECKBOX, f"onay{n}", (60, 220, 76, 236), field_value=False)
        add(T.PDF_WIDGET_TYPE_COMBOBOX, f"il{n}", (60, 260, 220, 280), choice_values=["Ankara", "Iğdır"], field_value="Ankara")
        add(T.PDF_WIDGET_TYPE_TEXT, f"kilit{n}", (60, 300, 220, 320), field_flags=1, field_value="sabit")
        p.set_rotation(rotation)
    d.save(path)
    return str(path)


def field(doc, page, name):
    ref = doc.pages[page]
    return ref, next(f for f in forms.fields_of(ref.source, ref.index) if f.name == name)


def fill(doc, page, name, value):
    ref, f = field(doc, page, name)
    doc.set_many_edits(forms.changes(doc.pages, ref, f, value))


def ink(page, box):
    pix = page.get_pixmap(dpi=144, clip=box)
    return sum(1 for i in range(0, len(pix.samples), pix.n) if sum(pix.samples[i:i + 3]) < 200)


@pytest.mark.parametrize("rotation", [0, 90])
def test_form_values_and_look(tmp_path, rotation):
    doc = PdfDocument(load_source(form_pdf(tmp_path / "f.pdf", rotation)))
    assert {f.name for f in forms.fields_of(doc.base, 0)} == {"ad0", "adres0", "onay0", "il0"}  # salt okunur alan yok
    fill(doc, 0, "ad0", "Şükrü Ağır İĞ")
    fill(doc, 0, "adres0", "Uzun bir adres satırı buraya sığmayınca\nalta geçer")
    fill(doc, 0, "onay0", "1")
    fill(doc, 0, "il0", "Iğdır")
    assert len(doc.pages[0].edits) == 1  # hepsi tek düzenlemede birikir
    write_pdf(doc.pages, doc.base, tmp_path / "o.pdf")
    out = pymupdf.open(tmp_path / "o.pdf")
    values = {w.field_name: w.field_value for w in out[0].widgets()}
    assert values["ad0"] == "Şükrü Ağır İĞ" and values["il0"] == "Iğdır" and values["onay0"] == "Yes"
    assert values["adres0"].endswith("alta geçer") and {w.field_value for w in out[1].widgets() if w.field_name == "ad1"} == {""}
    assert ink(out[0], field(doc, 0, "ad0")[1].box) > 80  # yazı sayfada gerçekten görünüyor
    assert ink(out[1], field(doc, 1, "ad1")[1].box) < 10
    view, _ = doc.pages[0].view
    assert ink(view.doc[0], field(doc, 0, "ad0")[1].box) > 80  # ekranda da
    assert "Şükrü" in out[0].get_text()
    doc.undo()
    assert forms.values_of(doc.pages[0])[field(doc, 0, "il0")[1].index] == "Ankara"
    fill(doc, 0, "onay0", "")
    assert forms.values_of(doc.pages[0])[field(doc, 0, "onay0")[1].index] == ""


def test_form_radio_comb_and_same_name(tmp_path):
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    path = str(tmp_path / "r.pdf")
    c = canvas.Canvas(path)
    f = c.acroForm
    f.radio(name="cins", value="E", x=60, y=700, selected=False)
    f.radio(name="cins", value="K", x=100, y=700, selected=True)
    f.textfield(name="no", x=60, y=640, width=220, height=24, maxlen=11, fieldFlags="comb")
    c.showPage()
    c.save()
    doc = PdfDocument(load_source(path))
    ref = doc.pages[0]
    first = forms.fields_of(ref.source, 0)[0]
    doc.set_many_edits(forms.changes(doc.pages, ref, first, "1"))
    fill(doc, 0, "no", "12345678901")
    write_pdf(doc.pages, doc.base, tmp_path / "o.pdf")
    out = pymupdf.open(tmp_path / "o.pdf")
    states = [out.xref_get_key(w.xref, "AS")[1] for w in out[0].widgets() if w.field_name == "cins"]
    assert states == ["/E", "/Off"]
    digits = [w[4] for w in out[0].get_text("words")]
    assert "".join(digits) == "12345678901"


def test_form_ui(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([form_pdf(tmp_path / "f.pdf")])
    reader = win.view.reader
    c, layer = reader.canvas, reader.canvas.form
    assert until(lambda: reader.banner.isVisible()) and "form" in reader.banner_text.text()
    uid = c.document.pages[0].uid

    def click(name):
        f = field(c.document, 0, name)[1]
        QTest.mouseClick(c.viewport(), L, NONE, layer._rect(uid, f).center().toPoint())
        return f
    click("ad0")
    assert layer.editor.isVisible() and layer.editor.hasFocus()
    QTest.keyClicks(layer.editor, "Turgut")
    QTest.keyClick(layer.editor, Qt.Key.Key_Tab)  # sonraki alana geçer
    assert forms.values_of(c.document.pages[0])[0] == "Turgut"
    QTest.keyClicks(layer.editor, "Sokak 1")
    QTest.keyClick(layer.editor, Qt.Key.Key_Tab)
    assert layer.editor is None and layer.focused[1] == field(c.document, 0, "onay0")[1].index
    QTest.keyClick(c, Qt.Key.Key_Space)
    values = forms.values_of(c.document.pages[0])
    assert values[1] == "Sokak 1" and values[2] == "1"
    click("onay0")
    assert forms.values_of(c.document.pages[0])[2] == ""
    il = click("il0")
    layer.menu.actions()[1].trigger()
    layer.menu.close()
    assert forms.values_of(c.document.pages[0])[il.index] == "Iğdır"
    click("ad0")
    QTest.keyClicks(layer.editor, "Deneme")
    QTest.keyClick(layer.editor, Qt.Key.Key_Escape)  # vazgeç
    assert forms.values_of(c.document.pages[0])[0] == "Turgut"
    click("ad0")
    layer.editor.setPlainText("Kaydederken açık kalan")
    win.save()
    assert "Kaydederken" in pymupdf.open(tmp_path / "f.pdf")[0].get_text()
    win._fill_form()
    win.open_paths([make(tmp_path / "A.pdf")])
    monkeypatch.setattr(mw, "ask", lambda *a, **k: True)  # kutuları arasın mı: evet
    win._fill_form()
    assert "Boş kutu bulunamadı" in win.toast.text()


# ---------------------------------------------------------------- filigran ve numara

@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_stamp(tmp_path, rotation):
    d = pymupdf.open(make(tmp_path / "a.pdf", 3))
    for p in d:
        p.set_rotation(rotation)
    d.save(tmp_path / "b.pdf")
    source = load_source(tmp_path / "b.pdf")
    s = stamp.Stamp(text="GİZLİDİR", number=stamp.NUMBERS[0][0], lines=(("ust-sol", "Rapor {dosya}"),), first_number=5,
                    pages=frozenset({1, 2}))
    out = pymupdf.open(stream=stamp.apply(source.refs(), source, s, "Bütçe"))
    assert "GİZLİDİR" not in out[0].get_text() and "Sayfa" not in out[0].get_text()
    page = out[1]
    assert "GİZLİDİR" in page.get_text() and "Sayfa 6 / 7" in page.get_text() and "Rapor Bütçe" in page.get_text()
    view = page.rect

    def where(text):
        r = page.search_for(text)[0] * page.rotation_matrix
        return r.normalize()
    number, head = where("Sayfa 6"), where("Rapor")
    assert number.y0 > view.height * 0.9 and abs((number.x0 + where("/ 7").x1) / 2 - view.width / 2) < 12  # altta ortada
    assert head.y1 < 40 and head.x0 < 40 and head.width > head.height  # ekranda düz duruyor


def test_stamp_logo_once_and_behind(tmp_path):
    source = load_source(make(tmp_path / "a.pdf", 4))
    import io
    buf = io.BytesIO()
    Image.effect_noise((400, 300), 90).convert("RGB").save(buf, "PNG")
    data = stamp.apply(source.refs(), source, stamp.Stamp(image=buf.getvalue(), angle=0, behind=True), "a")
    out = pymupdf.open(stream=data)
    images = {im[0] for p in out for im in p.get_images()}
    assert len(images) == 1  # logo bir kez gömülür
    assert all(p.get_images() for p in out)


def test_stamp_ui(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 3)])

    def run(dialog):
        dialog.show()
        assert until(lambda: not dialog.view.pixmap().isNull())
        assert dialog.go.isEnabled()
        dialog.number.setChecked(True)
        dialog.lines.setChecked(True)
        dialog.low.setText("{tarih}")
        dialog.low_place.setCurrentIndex(1)
        assert not dialog.go.isEnabled() and "aynı yerde" in dialog.note.text()
        dialog.low_place.setCurrentIndex(0)
        dialog.range.setText("2-9")
        assert not dialog.go.isEnabled()
        dialog.range.setText("2-3")
        assert dialog.go.isEnabled()
        dialog.go.click()
        return dialog.result()
    monkeypatch.setattr(mw.StampDialog, "exec", run)
    win._stamp()
    assert win.view.document.title == "A_damgali.pdf" and win.preview_bar.isVisible()
    text = [p.get_text() for p in win.view.document.base.doc]
    assert "TASLAK" not in text[0] and "TASLAK" in text[1] and "Sayfa 2 / 3" in text[1]


# ---------------------------------------------------------------- yer imleri

def test_bookmarks_follow_pages(tmp_path):
    d = pymupdf.open(make(tmp_path / "a.pdf", 4))
    d.set_toc([[1, "Giriş", 1, 100], [2, "Amaç", 2], [1, "Sonuç", 4]])
    d.save(tmp_path / "b.pdf")
    doc = PdfDocument(load_source(tmp_path / "b.pdf"))
    uids = [p.uid for p in doc.pages]
    bookmarks.add(doc, uids[2], "Bütçe", 50)
    bookmarks.rename(doc, uids[3], 0, "Son söz")
    doc.move([uids[3]], 0)
    write_pdf(doc.pages, doc.base, tmp_path / "o.pdf")
    assert pymupdf.open(tmp_path / "o.pdf").get_toc() == [[1, "Son söz", 1], [1, "Giriş", 2], [2, "Amaç", 3], [2, "Bütçe", 4]]
    y = pymupdf.open(tmp_path / "o.pdf").get_toc(False)[1][3]["to"].y
    assert abs(y - 100) < 1
    bookmarks.remove(doc, uids[0], 0)  # altındakiler kaybolmaz
    assert [(m.level, m.title) for _, _, m in bookmarks.outline(doc.pages)] == [(1, "Son söz"), (1, "Amaç"), (1, "Bütçe")]
    for _ in range(4):
        doc.undo()
    assert not doc.can_undo and [m.title for _, _, m in bookmarks.outline(doc.pages)] == ["Giriş", "Amaç", "Sonuç"]


def test_bookmarks_ui(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 5)])
    reader = win.view.reader
    before = reader.canvas.width()
    win._bookmarks()
    panel = reader.panel
    assert panel.isVisible() and panel.empty.isVisible() and reader.canvas.width() < before
    reader.canvas.go_to(3)
    panel.add.click()
    editor = QApplication.focusWidget()
    assert panel.tree.currentItem().text(0).startswith("A4")
    editor.setText("Üçüncü bölüm")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    wait(50)
    assert [m.title for _, _, m in bookmarks.outline(win.view.document.pages)] == ["Üçüncü bölüm"]
    reader.canvas.go_to(0)
    panel.tree.itemClicked.emit(panel.tree.topLevelItem(0), 0)
    assert reader.canvas.current_page() == 3
    panel.tree.setCurrentItem(panel.tree.topLevelItem(0))
    panel.remove.click()
    assert not bookmarks.outline(win.view.document.pages) and panel.empty.isVisible()
    win._undo()
    assert panel.tree.topLevelItemCount() == 1
    win.save()
    assert pymupdf.open(tmp_path / "A.pdf").get_toc() == [[1, "Üçüncü bölüm", 4]]


# ---------------------------------------------------------------- toplu işlem

def quiet(done, total):
    pass


def test_batch_core(tmp_path):
    good, bad = make(tmp_path / "İyi.pdf", 2), tmp_path / "bozuk.pdf"
    bad.write_bytes(b"degil")
    locked = tmp_path / "kilitli.pdf"
    src = load_source(good)
    write_pdf(src.refs(), src, locked, security.Protection("abc"))
    text = tmp_path / "not.txt"
    text.write_text("Merhaba ığüşöç\n" * 80, encoding="utf-8")
    pic = tmp_path / "resim.png"
    Image.new("RGB", (300, 200), "red").save(pic)
    files = [good, bad, locked, text, pic]
    before = {p: Path(p).read_bytes() for p in map(str, files)}
    out = tmp_path / "sonuc"

    def run(job, **more):
        return batch.run(files, batch.Options(job, out, **more), quiet)
    r = run("pdf")
    assert [x.ok for x in r] == [True, False, False, True, True] and "Zaten PDF" in r[0].note and "parolalı" in r[2].note
    made = pymupdf.open(r[3].output)
    assert made.page_count == 2 and "ığüşöç" in made[1].get_text()
    r = run("encrypt", protection=security.Protection("Gizli-1"))
    assert [x.ok for x in r] == [True, False, False, True, True]
    with pytest.raises(PasswordRequired):
        load_source(r[0].output)
    assert load_source(r[0].output, "Gizli-1").page_count == 2
    r = run("jpg")
    assert r[0].output.parent.name == "İyi" and len(list(r[0].output.parent.glob("*.jpg"))) == 2
    r = run("stamp", stamp=stamp.Stamp(text="KOPYA"))
    assert "KOPYA" in pymupdf.open(r[0].output)[0].get_text()
    r = run("compress")
    assert r[0].ok and pymupdf.open(r[0].output).page_count == 2
    again = run("stamp", stamp=stamp.Stamp(text="KOPYA"))
    assert again[0].output.exists() and "(2)" in again[0].output.name  # önceki sonucun üzerine yazmaz
    assert all(Path(p).read_bytes() == data for p, data in before.items())  # asıl dosyalar aynı


def test_batch_respects_restrictions(tmp_path):
    src = load_source(make(tmp_path / "a.pdf"))
    write_pdf(src.refs(), src, tmp_path / "k.pdf", security.Protection("", "sahip", allow_copy=False, allow_modify=False))
    for job, word in (("docx", "kopyalamaya"), ("stamp", "değiştirmeye"), ("compress", "değiştirmeye")):
        r = batch.run([tmp_path / "k.pdf"], batch.Options(job, tmp_path / "s", stamp=stamp.Stamp(text="X")), quiet)
        assert not r[0].ok and word in r[0].note


def test_batch_ui(win, tmp_path, monkeypatch):  # noqa: F811
    from ui.batch_dialog import BatchDialog
    a, b = make(tmp_path / "A.pdf", 2), make(tmp_path / "B.pdf", 1)
    d = BatchDialog(win, [a, b, a, str(tmp_path / "x.zip")], "encrypt")
    d.show()
    assert d.list.topLevelItemCount() == 2 and "desteklenmiyor" in d.summary.text() and not d.go.isEnabled()
    d.first.setText("Parola-123")
    d.second.setText("Parola-123")
    assert not d.go.isEnabled()  # tek mi ayrı mı söylenmeden başlamaz
    d.apart.click()
    assert d.go.isEnabled()
    d.go.click()
    assert until(lambda: not d.running and d.result() == 1)  # her şey yolunda: pencere kapanır, sonuç gösterilir
    assert [p.name for p in d.outputs] == ["A_sifreli.pdf", "B_sifreli.pdf"] and d.password == "Parola-123"
    assert sorted(p.name for p in tmp_path.glob("**/*.pdf")) == ["A.pdf", "B.pdf"]  # asıl klasöre hiçbir şey yazılmaz


def test_batch_goes_on_after_a_bad_file(win, tmp_path):  # noqa: F811
    from ui.batch_dialog import BatchDialog
    bad = tmp_path / "bozuk.pdf"
    bad.write_bytes(b"degil")
    d = BatchDialog(win, [make(tmp_path / "A.pdf", 1), str(bad)], "pdf")
    d.show()
    d.apart.click()
    d.go.click()
    assert until(lambda: not d.running and d.show_button.isVisible())
    assert "1 dosya atlandı" in d.summary.text() and d.go.isVisible() and d.go.isEnabled()
    d.list.setCurrentItem(d.list.topLevelItem(1))
    d.remove_button.click()
    d.go.click()  # bozuk dosyayı çıkarıp aynı pencerede yeniden başlatır
    assert until(lambda: d.result() == 1) and len(d.outputs) == 1


def run_batch(monkeypatch, one, prepare=lambda d: None):
    """Toplu işlem penceresini kullanıcı gibi doldurur ve bitmesini bekler."""
    def fake(d):
        d.show()
        wait(30)
        prepare(d)
        if d.asks_shape:
            assert not d.go.isEnabled()
            (d.one if one else d.apart).click()
        d.go.click()
        assert until(lambda: not d.running and d.outputs)
        d.close()
        return 1
    monkeypatch.setattr(mw.BatchDialog, "exec", fake)


def three_kinds(tmp_path):
    text, pic = tmp_path / "Not.txt", tmp_path / "Resim.png"
    text.write_text("Merhaba", encoding="utf-8")
    Image.new("RGB", (300, 200), "red").save(pic)
    return [make(tmp_path / "A.pdf", 2), str(text), str(pic)]


def test_batch_one_pdf_in_chosen_order(win, tmp_path, monkeypatch):  # noqa: F811
    files = three_kinds(tmp_path)

    def order(d):  # resmi en başa al
        d.list.setCurrentItem(d.list.topLevelItem(2))
        d.up.click()
        d.up.click()
        assert [os.path.basename(p) for p in d.paths()] == ["Resim.png", "A.pdf", "Not.txt"]
    run_batch(monkeypatch, True, order)
    win._to_pdf(files)
    doc = win.view.document
    assert len(win.views) == 1 and len(doc.pages) == 4 and doc.preview and doc.dirty and win.view.mode == "edit"
    assert doc.pages[0].source.doc[0].get_images() and "Merhaba" in doc.pages[3].source.doc[3].get_text()
    assert len(list(tmp_path.glob("*.pdf"))) == 1  # hiçbir şey kendiliğinden kaydedilmedi


def test_batch_apart_and_save_together(win, tmp_path, monkeypatch):  # noqa: F811
    run_batch(monkeypatch, False)
    win._to_pdf(three_kinds(tmp_path))
    assert [v.document.title for v in win.views] == ["A.pdf", "Not.pdf", "Resim.pdf"]
    assert win.view is win.views[0] and win.preview_bar.save_all.isVisible()
    out = tmp_path / "çıktı"
    out.mkdir()
    monkeypatch.setattr(mw.QFileDialog, "getExistingDirectory", lambda *a: str(out))
    monkeypatch.setattr(mw, "show_saved", lambda *a: None)
    win.preview_bar.save_all.click()
    assert sorted(p.name for p in out.iterdir()) == ["A.pdf", "Not.pdf", "Resim.pdf"]
    assert not any(v.document.dirty or v.document.preview for v in win.views)


def test_batch_images_are_shown_first(win, tmp_path, monkeypatch):  # noqa: F811
    shown = []
    monkeypatch.setattr(win, "_show_files", lambda files, note="": shown.extend(files))
    run_batch(monkeypatch, False)
    win._batch([make(tmp_path / "A.pdf", 2), make(tmp_path / "B.pdf", 1)], "jpg")
    assert len(shown) == 3 and all(p.exists() for p in shown) and not list(tmp_path.glob("*.jpg"))


def test_return_to_original(win, tmp_path, monkeypatch):  # noqa: F811
    path = make(tmp_path / "A.pdf", 4)
    win.open_paths([path])
    doc, button = win.view.document, win.big["revert"]
    first = doc.pages
    assert not button.isEnabled()
    for _ in range(5):
        doc.rotate([first[0].uid])
        doc.rotate([first[2].uid])
    doc.delete([first[3].uid])
    changed = doc.pages
    assert button.isEnabled()
    asked = []

    def answer(pick):
        monkeypatch.setattr(mw, "ask", lambda *a, **k: asked.append([o[0] for o in a[2]]) or pick(a[2]))
    answer(lambda options: None)
    button.click()
    assert doc.pages == changed  # sormadan yapmaz
    answer(lambda options: options[1][1])
    button.click()  # yalnızca bakılan sayfa
    assert asked[-1] == ["Vazgeç", "Yalnızca Bu Sayfa", "Bütün Belge"]
    assert doc.pages[0] == first[0] and doc.pages[2] == changed[2] and len(doc.pages) == 3
    win._undo()
    assert doc.pages == changed
    win.save()
    assert button.isEnabled()  # kaydettikten sonra da dönülebilir
    answer(lambda options: "all")
    button.click()
    assert doc.pages == first and doc.dirty and not button.isEnabled()
    win._undo()
    assert doc.pages == changed


def test_split_asks_then_shows(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 5)])
    source = win.view

    def fill(d):
        d.show()
        d.step.setValue(2)
        assert [len(p) for p in d.parts] == [2, 2, 1]
        return 1
    monkeypatch.setattr(mw.SplitDialog, "exec", fill)
    win.big["page-split"].click()
    assert [len(v.document.pages) for v in win.views] == [5, 2, 2, 1] and win.view is win.views[1]
    assert all(v.document.preview and v.document.dirty for v in win.views[1:]) and not source.document.dirty
    assert len(list(tmp_path.glob("*.pdf"))) == 1
    monkeypatch.setattr(mw, "ask", lambda *a, **k: "all")
    win.preview_bar.discard.click()
    assert win.views == [source]


def test_split_many_parts_asks_where(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 12)])
    monkeypatch.setattr(mw.SplitDialog, "exec", lambda d: d.single.click() or d.go.click() or 1)
    asked = []
    monkeypatch.setattr(mw, "ask", lambda *a, **k: asked.append(a[1]))
    win._split()
    assert "12 dosya" in asked[0] and len(win.views) == 1


def test_convert_asks_then_shows(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 3)])
    shown = []
    monkeypatch.setattr(mw.ConvertDialog, "exec", lambda d: d.go.click() or 1)
    monkeypatch.setattr(win, "_show_files", lambda files, note="": shown.extend(files))
    win.convert_menu.actions()[2].trigger()
    assert [p.name for p in shown] == ["A_01.jpg", "A_02.jpg", "A_03.jpg"] and all(p.exists() for p in shown)
    assert not list(tmp_path.glob("*.jpg"))


def test_mixed_files_ask_how_to_open(win, tmp_path, monkeypatch):  # noqa: F811
    files = three_kinds(tmp_path)
    for answer, tabs in ((None, 0), ("one", 1), ("apart", 4)):
        monkeypatch.setattr(mw, "ask", lambda *a, **k: answer)
        win.open_many(files)
        assert len(win.views) == tabs
    assert len(win.views[0].document.pages) == 4


# ---------------------------------------------------------------- kurtarma

def test_recovery(win, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win.recovery._timer, "interval", lambda: 0)
    path = make(tmp_path / "A.pdf", 3)
    win.open_paths([path])
    doc = win.view.document
    win.recovery.write()
    assert not list(win.recovery.root.glob("*.pdf"))  # değişiklik yokken kopya tutulmaz
    doc.delete([doc.pages[0].uid])
    win.recovery.write()
    assert until(lambda: list(win.recovery.root.glob("*.pdf")) and win.recovery._written)
    assert recovery.left_behind() == []  # açık pencerenin işine dokunulmaz
    # program çöktü: kilit kalkar, klasör kalır
    crashed = tmp_path / "kurtarma" / "coken"
    import shutil
    shutil.copytree(win.recovery.root, crashed, ignore=shutil.ignore_patterns("kilit"))
    saved = recovery.left_behind()
    assert len(saved) == 1 and saved[0].title == "A.pdf" and str(saved[0].origin) == path
    win.save()
    win.recovery.write()
    assert not list(win.recovery.root.glob("*.pdf"))  # kaydedilince kopya silinir
    monkeypatch.setattr(mw, "ask", lambda *a, **k: "back")
    count = len(win.views)
    win.offer_recovery()
    assert len(win.views) == count + 1 and len(win.view.document.pages) == 2 and win.view.document.dirty
    assert "geri getirildi" in win.preview_bar.text.text() and win.preview_bar.overwrite.isVisible()
    win.recovery.write()
    assert until(lambda: not saved[0].data.exists())  # yeni kopyası yazılınca eskisi gider


def test_recovery_survives_a_real_crash(tmp_path):
    code = f"""
import os, sys
sys.path.insert(0, {str(ROOT)!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from pathlib import Path
from PySide6.QtWidgets import QApplication
app = QApplication([])
from core import recovery
recovery.folder = lambda: Path({str(tmp_path)!r}) / "k"
(Path({str(tmp_path)!r}) / "k").mkdir()
from core.pdf_document import PdfDocument, load_source
r = recovery.Recovery()
d = PdfDocument(load_source({make(tmp_path / "A.pdf", 3)!r}), path={str(tmp_path / "A.pdf")!r})
r.watch(d)
d.delete([d.pages[0].uid])
r.write(); r._writer.wait()
os._exit(9)
"""
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 9
    old = recovery.folder
    recovery.folder = lambda: tmp_path / "k"
    try:
        saved = recovery.left_behind()
    finally:
        recovery.folder = old
    assert len(saved) == 1 and load_source(saved[0].data).page_count == 2


# ---------------------------------------------------------------- sağ tık menüsü

class FakeRegistry(types.ModuleType):
    HKEY_CURRENT_USER, REG_SZ, KEY_READ = "HKCU", 1, 1

    def __init__(self):
        super().__init__("winreg")
        self.keys = {}

    class _Key:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    def CreateKey(self, _, path):
        parts = path.split("\\")
        for n in range(1, len(parts) + 1):
            self.keys.setdefault("\\".join(parts[:n]), {})
        return self._Key(path)

    def OpenKey(self, _, path, *__):
        if path not in self.keys:
            raise FileNotFoundError(path)
        return self._Key(path)

    def EnumKey(self, key, n):
        found = sorted(k for k in self.keys if k.startswith(key.path + "\\") and "\\" not in k[len(key.path) + 1:])
        if n >= len(found):
            raise OSError
        return found[n].rsplit("\\", 1)[1]

    def DeleteKey(self, _, path):
        assert not any(k.startswith(path + "\\") for k in self.keys), "alt anahtarı olan anahtar silinemez"
        del self.keys[path]

    def SetValueEx(self, key, name, _, kind, value):
        self.keys[key.path][name] = value

    def QueryValueEx(self, key, name):
        if name not in self.keys[key.path]:
            raise FileNotFoundError(name)
        return self.keys[key.path][name], 1


def test_shell_menu_registry(monkeypatch, tmp_path):
    fake = FakeRegistry()
    monkeypatch.setitem(sys.modules, "winreg", fake)
    monkeypatch.setattr(shell.sys, "platform", "win32")
    monkeypatch.setattr(shell, "_notify", lambda *_: None)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    fake.CreateKey(0, r"Software\Classes\SystemFileAssociations\.pdf\shell\Baskasi\command")
    assert not shell.installed()
    assert shell.install() and shell.installed()
    root = r"Software\Classes\SystemFileAssociations"
    first = fake.keys[rf"{root}\.pdf\shell\PDFPratik\shell\01_birlestir\command"][""]
    assert first.endswith('--sag birlestir "%1"') and "main.py" in first
    assert fake.keys[rf"{root}\.docx\shell\PDFPratik\shell\00_pdf"]["MUIVerb"] == "PDF'e çevir"
    for ext in (".xlsx", ".pptx", ".jpg", ".tiff", ".txt"):
        assert rf"{root}\{ext}\shell\PDFPratik" in fake.keys
    monkeypatch.setattr(shell, "command", lambda: '"D:\\yeni\\PDFPratik.exe"')
    assert not shell.installed()  # klasör taşınınca yeniden kurulur
    shell.remove()
    assert not any("PDFPratik" in k for k in fake.keys)
    assert rf"{root}\.pdf\shell\Baskasi\command" in fake.keys  # başka programlara dokunulmaz


def test_many_copies_become_one_job(tmp_path):
    """Windows her dosya için ayrı kopya başlatır; hepsi tek işte toplanmalı."""
    code = ("import sys,json; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from core import shell; "
            "print(json.dumps(shell.collect('birlestir', [sys.argv[3]], root=Path(sys.argv[2]))))")
    root = tmp_path / "sira"
    root.mkdir()
    names = [str(tmp_path / f"Dosya {n}.pdf") for n in range(1, 21)]
    jobs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(root), n], stdout=subprocess.PIPE) for n in names]
    answers = [json.loads(j.communicate(timeout=60)[0]) for j in jobs]
    found = [a for a in answers if a]
    assert sorted(sum(found, [])) == sorted(names)  # hiçbiri kaybolmaz
    assert all(a == sorted(a, key=shell.natural) for a in found) and not list(root.iterdir())
    if len(found) == 1:
        assert found[0] == names  # Dosya 2, Dosya 10'dan önce


def test_dead_copy_does_not_block(tmp_path):
    (tmp_path / "pdf.kilit").touch()
    os.utime(tmp_path / "pdf.kilit", (time.time() - 30,) * 2)
    assert shell.collect("pdf", ["a.docx"], 0.1, tmp_path) == [os.path.abspath("a.docx")]


def test_run_job(win, tmp_path, monkeypatch):  # noqa: F811
    a, b = make(tmp_path / "A.pdf", 2), make(tmp_path / "B.pdf", 3)
    pic = tmp_path / "r.png"
    Image.new("RGB", (200, 300), "blue").save(pic)
    win.run_job("birlestir", [a, b, str(pic)])
    assert len(win.view.document.pages) == 6 and win.view.mode == "merge"
    seen = []
    monkeypatch.setattr(mw.BatchDialog, "exec", lambda d: seen.append((d.job.currentData(), len(d.paths()))))
    for action in ("sikistir", "word", "resim", "sifrele"):
        win.run_job(action, [a, b])
    win.run_job("pdf", [str(pic), str(pic).replace("r.png", "r.png")])
    assert seen[:4] == [("compress", 2), ("docx", 2), ("jpg", 2), ("encrypt", 2)]
    win.run_job("pdf", [str(pic)])
    assert win.view.document.title == "r.pdf"
    ran = []
    monkeypatch.setattr(win, "_compress", lambda: ran.append("c"))
    win.run_job("sikistir", [a])
    assert ran == ["c"] and win.view.document.title == "A.pdf"


def test_single_window(win, tmp_path):  # noqa: F811
    from ui.instance import Listener, hand_over
    got = []
    name = f"pdfpratik-test-{os.getpid()}"
    assert not hand_over("ac", [], name)
    listener = Listener(lambda *job: got.append(job), name, win)
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); from PySide6.QtCore import QCoreApplication; "
            f"a = QCoreApplication([]); from ui.instance import hand_over; print(hand_over('ac', ['çğ ı.pdf'], {name!r}))")
    other = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    assert until(lambda: other.poll() is not None and got)
    assert other.stdout.read().strip() == b"True" and got == [("ac", ["çğ ı.pdf"])]
    listener.server.close()


# ---------------------------------------------------------------- tarama ve metin

class Prop:
    def __init__(self, number, value, name=""):
        self.PropertyID, self.Value, self.Name = number, value, name


class PaperEmpty(Exception):
    excepinfo = (0, "", "", None, 0, 0x80210003 - 2 ** 32)


class Item:
    def __init__(self, sheets):
        self.sheets, self.Properties = sheets, [Prop(n, 0) for n in (6146, 6147, 6148, 6149, 6150, 6151, 6152)]

    def Transfer(self, _):
        if not self.sheets:
            raise PaperEmpty
        color = self.sheets.pop(0)
        w, h = (next(p.Value for p in self.Properties if p.PropertyID == n) for n in (6151, 6152))
        return types.SimpleNamespace(SaveFile=lambda path: Image.new("RGB", (w, h), color).save(path, "PNG"))


class Manager:
    def __init__(self, sheets):
        item = Item(sheets)
        device = types.SimpleNamespace(Properties=[Prop(3088, 0), Prop(3096, 0), Prop(3074, 8500), Prop(3075, 11690)],
                                       Items=lambda n: item)
        self.item, self.device = item, device
        self.DeviceInfos = [types.SimpleNamespace(DeviceID="x", Type=1, Connect=lambda: device)]


def test_scanner(tmp_path):
    m = Manager(["red", "green", "blue"])
    pages = scanner._scan(m, scanner.Order("x", 2, 100, feeder=True, duplex=True), lambda n: None, lambda: False)
    assert len(pages) == 3 and m.device.Properties[0].Value == 5 and m.item.Properties[0].Value == 2
    assert len(scanner._scan(Manager(["red", "blue"]), scanner.Order("x"), lambda n: None, lambda: False)) == 1  # cam: tek sayfa
    doc = pymupdf.open(stream=scanner.to_pdf([(p, 100) for p in pages]))
    assert doc.page_count == 3 and abs(doc[0].rect.width - 595) < 2 and abs(doc[0].rect.height - 842) < 2
    with pytest.raises(Exception, match="kâğıt yok"):
        scanner._scan(Manager([]), scanner.Order("x", feeder=True), lambda n: None, lambda: False)
    with pytest.raises(Exception, match="bulunamadı"):
        scanner._scan(Manager([]), scanner.Order("yok"), lambda n: None, lambda: False)


def test_scan_ui(win, tmp_path, monkeypatch):  # noqa: F811
    m = Manager(["white", "red"])
    monkeypatch.setattr(scanner, "devices", lambda: [scanner.Device("x", "Ofis Tarayıcısı")])
    monkeypatch.setattr(scanner, "scan", lambda order, page_done=None, stopped=lambda: False:
                        scanner._scan(m, order, lambda n: None, stopped))

    def run(d):
        d.show()
        assert d.device.currentText() == "Ofis Tarayıcısı" and not d.go.isEnabled()
        d.scan_button.click()
        d.scan_button.click()
        assert d.list.count() == 2 and "1 sayfa alınmayacak" in d.count.text()  # beyaz sayfa boş sayılır
        d.list.clearSelection()
        d.list.item(0).setSelected(True)
        d.remove.click()
        assert d.list.count() == 1
        d.read.setChecked(False)
        d.go.click()
        return d.result()
    monkeypatch.setattr(mw.ScanDialog, "exec", run)
    win._scan()
    assert win.view.document.title == "Taranan.pdf" and len(win.view.document.pages) == 1 and win.view.document.dirty


def test_text_files():
    assert plain_text.decode("ışık".encode("cp1254")) == "ışık" == plain_text.decode("ışık".encode("utf-16"))
    doc = pymupdf.open(stream=plain_text.to_pdf(("kelime " * 60 + "\n\n" + "x" * 300).encode()))
    words = doc[0].get_text("words")
    assert max(w[2] for w in words) < 595 - 50 and "".join(w[4] for w in words).count("x") == 300
    assert pymupdf.open(stream=plain_text.to_pdf(b"")).page_count == 1


def test_settings_have_new_switches(win):  # noqa: F811
    from ui.settings_dialog import SettingsDialog
    d = SettingsDialog(win)
    d.recovery_box.setChecked(False)
    assert not settings.recovery_on() and settings.shell_menu()


# ---------------------------------------------------------------- ayarını açık bırakan sayfalar

@pytest.mark.parametrize("left_open", [b"q 0.1 0 0 0.1 0 0 cm", b"q 0.24 0 0 0.24 0 0 cm BT 3 Tr ET", b"0 0 1 1 re W n", b"Q Q"])
@pytest.mark.parametrize("turn", [0, 90])
def test_added_things_show_on_careless_pages(tmp_path, left_open, turn):
    """Bazı tarayıcıların PDF'i ölçek veya kırpma ayarını açık bırakır; filigran, numara ve yazı yine görünmeli."""
    from dataclasses import replace
    from core import editor_engine as ee
    from core.pdf_document import Source, pdf_bytes
    d = pymupdf.open()
    p = d.new_page()
    white = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 60, 80))
    white.clear_with(255)
    p.insert_image(p.rect, pixmap=white)
    x = p.get_contents()[-1]
    d.update_stream(x, d.xref_stream(x) + b"\n" + left_open + b"\n")
    p.set_rotation(turn)
    source = Source(d.tobytes(), "tarama.pdf")

    def reds(data, box):
        pix = pymupdf.open(stream=data)[0].get_pixmap()
        x0, y0, x1, y1 = (round(v) for v in box)
        return sum(pix.pixel(a, b)[1] < 120 for a in range(x0, x1) for b in range(y0, y1))
    w, h = source.refs()[0].size
    red = (1, 0, 0)
    done = stamp.apply(source.refs(), source, stamp.Stamp(text="TASLAK", angle=90, opacity=100, color=red), "a")
    assert reds(done, (w * 0.3, h * 0.2, w * 0.7, h * 0.8)) > 1500
    done = stamp.apply(source.refs(), source, stamp.Stamp(number="Sayfa {n} / {toplam}", ink=red), "a")
    assert reds(done, (w * 0.35, h - 45, w * 0.65, h - 10)) > 40
    assert stamp.preview(source.refs()[0], 0, 1, stamp.Stamp(number="{n}"), "a", 300).width() == 300
    ref = source.refs()[0]
    text = ee.TextEdit(100, 100, "Merhaba", size=30, color=red, angle=ref.rotation)
    data = pdf_bytes([replace(ref, edits=(text,), look=10 ** 9)], source)
    pix = pymupdf.open(stream=data)[0].get_pixmap()
    assert sum(pix.pixel(a, b)[1] < 120 for a in range(pix.width) for b in range(pix.height)) > 300


# ---------------------------------------------------------------- sayfayı büyütme

def test_enlarge_a_page_and_come_back(win, tmp_path):  # noqa: F811
    from PySide6.QtTest import QTest
    from tests.test_ui import L, NONE
    win.open_paths([make(tmp_path / "A.pdf", 30)], "merge")
    wait(100)
    desk = win.view.desk
    c, look = desk.canvas, desk.look
    c.verticalScrollBar().setValue(300)
    at = c.verticalScrollBar().value()
    i = next(n for n in c._visible() if c.card_rect(n).top() > 10)
    QTest.mouseDClick(c.viewport(), L, NONE, c.card_rect(i).center().toPoint())
    assert look.isVisible() and look.index == i and look.geometry() == desk.rect()
    assert until(lambda: not look.sheet.image.isNull())
    small = look.sheet.image.width()
    look.larger.click()
    assert until(lambda: look.sheet.image.width() > small)
    QTest.keyClick(look, Qt.Key.Key_Right)
    assert look.index == i + 1 and look.sheet.zoom == 1
    QTest.keyClick(look, Qt.Key.Key_Delete)
    assert len(win.view.document.pages) == 30  # büyükken yanlışlıkla silinmez
    look.back.click()
    assert not look.isVisible() and c.verticalScrollBar().value() == at  # her şey eski yerinde
    c.set_selection([win.view.document.pages[4].uid])
    desk.bar.look.emit()
    assert look.index == 4
    QTest.keyClick(look, Qt.Key.Key_Escape)
    assert not look.isVisible() and c.selected == {win.view.document.pages[4].uid} and not win.view.document.dirty


def test_enlarge_in_other_windows(win, tmp_path):  # noqa: F811
    from core import areas
    from ui.area_dialog import AreaDialog
    from ui.printing import PrintDialog
    from ui.scan_dialog import ScanDialog
    from ui.stamp_dialog import StampDialog
    win.open_paths([make(tmp_path / "A.pdf", 3)])
    doc = win.view.document
    png = pymupdf.open(tmp_path / "A.pdf")[0].get_pixmap(dpi=60).tobytes("png")
    scan = ScanDialog(win)
    scan.add([png, png], 60)
    scan.list.setCurrentRow(1)
    area = AreaDialog(win, areas.plain_copy(doc.pages, doc.base), 0, (50, 50, 150, 100))
    marked = StampDialog(win, doc.pages, "A", 1, stamp.Stamp(text="TASLAK"))
    for dialog, opener in ((PrintDialog(win, doc, 0), lambda d: d.enlarge.click()), (scan, lambda d: d.enlarge.click()),
                           (marked, lambda d: d.enlarge.click()), (area, lambda d: d.list.itemDoubleClicked.emit(d.list.item(0)))):
        dialog.show()
        wait(60)
        opener(dialog)
        assert dialog.look.isVisible(), (type(dialog).__name__, getattr(dialog, "sheets", 0), dialog.isVisible())
        assert until(lambda: not dialog.look.sheet.image.isNull())
        dialog.look.back.click()
        assert dialog.isVisible() and not dialog.look.isVisible()
        dialog.list.clear() if dialog is scan else None
        dialog.reject()


def test_pick_several_pages(win, tmp_path):  # noqa: F811
    from PySide6.QtTest import QTest
    from tests.test_ui import L, NONE
    win.open_paths([make(tmp_path / "A.pdf", 12)], "edit")
    wait(60)
    desk = win.view.desk
    c, uids = desk.canvas, [p.uid for p in win.view.document.pages]
    assert c.selected == {uids[0]} and c.implicit and not c.chosen  # bakılan sayfa seçili gelir
    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier

    def click(i, keys=NONE):
        QTest.mouseClick(c.viewport(), L, keys, c.card_rect(i).center().toPoint())
    click(3)
    assert c.selected == {uids[3]} and c.chosen
    click(0, ctrl), click(5, ctrl)
    assert c.selected == {uids[0], uids[3], uids[5]} and "3 sayfa" in desk.bar.label.text()
    click(3, ctrl)
    assert c.selected == {uids[0], uids[5]}
    click(1), click(4, shift)
    assert c.selected == set(uids[1:5])
    desk.all_button.click()
    assert len(c.selected) == 12 and "Kaldır" in desk.all_button.text()
    desk.all_button.click()
    assert not c.selected and "Hepsini" in desk.all_button.text()
    # boş yerden sürükleyip çerçeve içine alma
    a, b = c.card_rect(0).topLeft().toPoint() - QPoint(12, 12), c.card_rect(2).center().toPoint()
    QTest.mousePress(c.viewport(), L, NONE, a)
    for k in (1, 2, 3):
        QTest.mouseMove(c.viewport(), a + (b - a) * k / 3)
    QTest.mouseRelease(c.viewport(), L, NONE, b)
    assert c.selected == set(uids[:3]) and not c._band
    assert [p.uid for p in win.view.document.pages] == uids  # sıra bozulmaz
