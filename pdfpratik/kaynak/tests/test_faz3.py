"""Faz 3: profiller, toplu karartma, derin temizlik, karşılaştırma, güncelleyici."""
import io
import random
import re
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import comparator, compressor, editor_engine as ee, redactor, security  # noqa: E402
from core.pdf_document import load_source  # noqa: E402
from tests.test_ui import L, NONE, app, make, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FONT = str(ee.font_file(ee.font_families()[0], False, False))


def tckn(seed):
    r = random.Random(seed)
    d = [r.randint(1, 9)] + [r.randint(0, 9) for _ in range(8)]
    d.append((sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10)
    d.append(sum(d[:10]) % 10)
    return "".join(map(str, d))


ID = tckn(3)
LINES = [f"Kimlik {ID} ama 12345678901 geçersiz", "IBAN TR33 0006 1005 1978 6457 8413 26 son",
         "Yaz: ayse.kaya@ornek.com.tr hemen", "GSM 0532 123 45 67 ve +90 (212) 555 66 77 var",
         "Ayşe KAYA ile ayşe kaya'nın payı 12.500,00 TL", "Kayalık bu satır aynen kalmalı"]


def secret_pdf(path, rotation=0, step=12):
    d = pymupdf.open()
    for _ in range(2):
        p = d.new_page()
        for i, text in enumerate(LINES):
            p.insert_text((60, 100 + i * step), text, fontsize=11, fontname="F0", fontfile=FONT)
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(300, 600, 400, 620),
                       "uri": "mailto:ayse.kaya@ornek.com.tr"})
        p.set_rotation(rotation)
    d.set_metadata({"author": "Ayşe Kaya"})
    d.set_toc([[1, "Ayşe Kaya dosyası", 1]])
    d.save(path)
    return str(path)


def redact(result, chosen, path):
    done = redactor.apply(result, chosen)
    assert not done.left
    Path(path).write_bytes(done.data)


def everything(doc):
    """Dosyadaki bütün açılmış akışlar ve nesneler."""
    return b"".join(doc.xref_object(x).encode() + (doc.xref_stream(x) or b"" if doc.xref_is_stream(x) else b"")
                    for x in range(1, doc.xref_length()))


# ---------------------------------------------------------------- sıkıştırma

def test_profiles_match_the_brief():
    web, balanced, high = (compressor.settings_at(p[4]) for p in compressor.PROFILES)
    assert 110 <= web[0] <= 120 and 55 <= web[1] <= 65
    assert balanced == (150, 75) and 220 <= high[0] <= 250 and high[1] == 88
    values = [compressor.settings_at(n) for n in range(100)]
    assert values == sorted(values) and compressor.settings_at(100)[0] is None


def picture_pdf(path, pages=3):
    d = pymupdf.open()
    for n in range(pages):
        im = Image.effect_noise((1500, 2100), 50).convert("RGB")
        ImageDraw.Draw(im).ellipse((200, 200 + n * 100, 1200, 1300), fill=(200, 30, 30))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=95)
        p = d.new_page()
        p.insert_image(p.rect, stream=b.getvalue())
        p.insert_text((50, 60), f"yazı katmanı {n}", fontname="F0", fontfile=FONT)
        p.draw_line((50, 80), (300, 80))
    d.save(path)
    return str(path)


def test_estimate_is_close_and_text_stays(tmp_path):
    from core.shrink import Estimator
    data = Path(picture_pdf(tmp_path / "r.pdf")).read_bytes()
    guess = Estimator(data)
    for at in (20, 50, 80):
        out, _ = compressor.compress(data, None, False, at)
        assert abs(guess.size(*compressor.settings_at(at)) - len(out)) < 0.25 * len(out) + 60_000
        d = pymupdf.open(stream=out)
        assert "yazı katmanı 2" in d[2].get_text() and len(d[0].get_drawings()) == 1 and len(d[0].get_images()) == 1


def test_result_opens_in_tab_then_saves(win, tmp_path, monkeypatch):  # noqa: F811
    path = Path(picture_pdf(tmp_path / "r.pdf", 1))
    before = path.read_bytes()
    win.open_paths([make(tmp_path / "ilk.pdf"), str(path), make(tmp_path / "son.pdf")])

    def run(dialog):
        dialog.show()
        while not dialog.go.isEnabled():
            wait(20)
        dialog.go.click()  # hesap bitmeden basıldı
        for _ in range(200):
            if dialog.result():
                break
            wait(50)
        return dialog.result()
    monkeypatch.setattr(mw.CompressPanel, "exec", run)
    win._show(win.views[1])
    win._compress()
    assert path.read_bytes() == before and not win.saved  # hiçbir şey kaydedilmedi, sormadı
    assert [v.document.title for v in win.views] == ["ilk.pdf", "r.pdf", "son.pdf", "r_sikistirilmis.pdf"]
    bar = win.preview_bar
    assert bar.isVisible() and bar.overwrite.isVisible() and "tasarruf" in bar.text.text() and win.view.document.dirty
    win.grab().save(str(tmp_path.parent / "onizleme.png"))
    win._show(win.views[0])
    assert not bar.isVisible()  # şerit yalnızca sonuç sekmesinde
    win._show(win.views[3])
    bar.discard.click()  # sormadan kapanır, asıl belgeye döner
    assert len(win.views) == 3 and win.view.document.title == "r.pdf" and path.read_bytes() == before
    win._compress()
    small = win.view.document.base.data
    monkeypatch.setattr(mw, "ask", lambda *a, **k: True)
    bar.overwrite.click()
    assert path.read_bytes() == small and len(small) < len(before) / 3  # gösterilen dosya aynen yazılır
    assert [v.document.title for v in win.views] == ["ilk.pdf", "son.pdf", "r.pdf"]
    assert not win.view.document.dirty and not bar.isVisible()


# ---------------------------------------------------------------- karartma

def test_patterns():
    assert redactor.valid_tckn(ID) and not redactor.valid_tckn("12345678901") and not redactor.valid_tckn("0" * 11)
    wrong = ID[:10] + str((int(ID[10]) + 1) % 10)
    kinds = list(redactor.KINDS)
    hits = redactor._find(f"{ID} {wrong} TR330006100519786457841326 a@b.com 0(532) 123 45 67 2125556677 850 222 33 44",
                          kinds, [])
    assert [k for k, _, _ in hits] == ["tckn", "iban", "email", "phone", "phone", "phone"]
    assert redactor.split_words("Ali Veli, 12.500,00\nABC A.Ş.") == ["Ali Veli", "12.500,00", "ABC A.Ş."]


@pytest.mark.parametrize("rotation", [0, 90, 270])
def test_redaction_is_real(tmp_path, rotation):
    source = load_source(secret_pdf(tmp_path / "g.pdf", rotation))
    result = redactor.scan(source.refs(), source, list(redactor.KINDS), ["Ayşe Kaya", "12.500,00"])
    pages = [m for m in result.matches if m.page == 0]
    assert [m.kind for m in pages] == ["tckn", "iban", "email", "phone", "phone", "word", "word", "word"]
    redact(result, result.matches, tmp_path / "k.pdf")
    d = pymupdf.open(tmp_path / "k.pdf")
    text = " ".join(p.get_text() for p in d)
    for word in (ID, "TR33", "8413", "ornek.com", "0532", "555", "KAYA", "kaya'", "12.500"):
        assert word not in text, word
        assert word == "KAYA" or not any(p.search_for(word) for p in d), word
    for word in ("12345678901", "geçersiz", "Kimlik", "son", "hemen", "payı", "Kayalık bu satır aynen kalmalı"):
        assert word in text, word  # komşu yazı ve satırlar durur
    raw = everything(d)
    assert b"ornek.com" not in raw and "Kaya".encode("utf-16-be") not in raw and ID.encode() not in raw
    assert "Kaya" not in str(d.metadata) and "Kaya" not in str(d.get_toc())
    # kalan harfler yerinden oynamadı
    old = {w[4]: w[:4] for w in pymupdf.open(tmp_path / "g.pdf")[0].get_text("words")}
    for w in d[0].get_text("words"):
        if w[4] in ("geçersiz", "hemen", "TL", "var"):
            assert max(abs(x - y) for x, y in zip(w, old[w[4]])) < 0.6, w
    black = d[0].get_pixmap(dpi=72)
    assert sum(black.pixel(x, y) == (0, 0, 0) for x in range(0, black.width, 2) for y in range(0, black.height, 2)) > 200


def test_redaction_erases_scan_pixels(tmp_path):
    from PySide6.QtCore import QPointF as P
    im = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(im).text((200, 300), "GIZLI AD", fill="black", font_size=60)
    b = io.BytesIO()
    im.save(b, "PNG")
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_image(p.rect, stream=b.getvalue())
    k = 595 / 1240
    p.insert_text((200 * k, 355 * k), "GIZLI AD", fontsize=30, render_mode=3)  # OCR katmanı
    d.save(tmp_path / "t.pdf")
    source = load_source(tmp_path / "t.pdf")
    result = redactor.scan(source.refs(), source, [], ["gizli ad"])
    redact(result, result.matches, tmp_path / "k.pdf")
    out = pymupdf.open(tmp_path / "k.pdf")
    assert "GIZLI" not in out[0].get_text()
    pix = pymupdf.Pixmap(out, out[0].get_images()[0][0])  # resmin kendisinde harf kalmadı
    assert P(0, 0) is not None
    row = [pix.pixel(x, 335) for x in range(210, 420)]
    assert len(set(row)) == 1


def test_scan_warns_and_covers_forms(tmp_path):
    d = pymupdf.open()
    p = d.new_page()
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect, w.field_value = "no", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, 60, 260, 80), ID
    p.add_widget(w)
    p.add_text_annot((300, 300), f"not: {ID}")
    q = d.new_page()
    b = io.BytesIO()
    Image.new("RGB", (50, 50), "red").save(b, "PNG")
    q.insert_image(q.rect, stream=b.getvalue())
    layer = d.add_ocg("kapalı", on=False)
    d[0].insert_text((60, 200), "KAPALIYAZI", oc=layer)
    d.save(tmp_path / "f.pdf")
    source = load_source(tmp_path / "f.pdf")
    result = redactor.scan(source.refs(), source, ["tckn"], [])
    assert result.flattened and result.unreadable == [1] and len(result.matches) == 1
    redact(result, result.matches, tmp_path / "k.pdf")
    out = pymupdf.open(tmp_path / "k.pdf")
    raw = everything(out)
    assert ID.encode() not in raw and b"KAPALI" not in raw and ID not in out[0].get_text()


def test_unticked_match_stays(tmp_path):
    source = load_source(secret_pdf(tmp_path / "g.pdf"))
    result = redactor.scan(source.refs(), source, ["tckn"], [])
    redact(result, result.matches[:1], tmp_path / "k.pdf")
    out = pymupdf.open(tmp_path / "k.pdf")
    assert ID not in out[0].get_text() and ID in out[1].get_text()


def test_security_center_ui(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([secret_pdf(tmp_path / "g.pdf")])
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda s, t, st, f, sel, o: (st + ".pdf", sel))

    def fill(dialog):
        dialog.show()
        assert list(dialog.tabs) == ["encrypt", "redact", "clean"]
        dialog.words.setPlainText("Ayşe Kaya")
        dialog.scan_button.click()
        assert dialog.found.text() == f"{dialog.list.count()} eşleşme bulundu" and dialog.list.count() == 16
        wait(50)
        dialog.grab().save(str(tmp_path.parent / "karartma.png"))
        dialog.list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert "15 seçili" in dialog.found.text()
        dialog.redact_button.click()
        return dialog.result()
    monkeypatch.setattr(mw.SecurityDialog, "exec", fill)
    win._security("redact")
    assert win.view.document.title == "g_karartilmis.pdf" and not (tmp_path / "g_karartilmis.pdf").exists()
    assert "15 yer" in win.preview_bar.text.text() and not win.preview_bar.warning.isVisible()
    wait(300)
    bar = win.preview_bar
    assert bar.switch.isVisible() and "Sayfa Rengi" in bar.switch.text() and len(win.views) == 2

    def dark():
        page = win.view.document.base.doc[1].get_pixmap(dpi=72)
        return sum(page.pixel(x, y) == (0, 0, 0) for x in range(60, 400) for y in range(90, 160))
    black = dark()
    bar.switch.click()  # sonradan sayfa rengi, sonra yine siyah
    assert len(win.views) == 2 and "Siyah" in bar.switch.text() and dark() < black / 3
    assert ID not in win.view.document.base.doc[1].get_text()
    bar.switch.click()
    assert dark() == black and len(win.views) == 2
    wait(200)
    win.grab().save(str(tmp_path.parent / "karartma_sonuc.png"))
    win.preview_bar.save_as.click()
    out = pymupdf.open(tmp_path / "g_karartilmis.pdf")
    assert ID in out[0].get_text() and ID not in out[1].get_text()
    win._show(win.views[0])

    def clean(dialog):
        dialog.show()
        wait(50)
        dialog.grab().save(str(tmp_path.parent / "temizlik.png"))
        assert set(dialog.traces) == {"metadata"}
        dialog.clean_button.click()
        return dialog.result()
    monkeypatch.setattr(mw.SecurityDialog, "exec", clean)
    win._security("clean")
    assert "Silinen gizli bilgiler:\n•  " in win.preview_bar.text.text()
    win.preview_bar.save_as.click()
    assert not pymupdf.open(tmp_path / "g - temiz.pdf").metadata["author"]


# ---------------------------------------------------------------- temizlik

def dirty_pdf(path):
    d = pymupdf.open()
    p = d.new_page()
    off, on = d.add_ocg("gizli", on=False), d.add_ocg("açık", on=True)
    p.insert_text((50, 50), "GIZLI(KATMAN", oc=off)
    p.insert_text((50, 90), "gorunen")
    p.insert_text((50, 130), "acikkatman", oc=on)
    p.insert_text((50, 170), "SAYDAMYAZI", render_mode=3)
    note = p.add_text_annot((300, 300), "GIZLIYORUM")
    note.set_info(title="Yazan Kisi")
    note.set_flags(pymupdf.PDF_ANNOT_IS_HIDDEN)
    note.update()
    seen = p.add_text_annot((300, 400), "gorunen not")
    seen.set_info(title="Baska Kisi")
    seen.update()
    d.embfile_add("ek.txt", b"EKICERIK")
    d.set_metadata({"author": "Yazan Kisi", "creator": "Program"})
    d.set_xml_metadata("<x>Yazan Kisi</x>")
    js = d.get_new_xref()
    d.update_object(js, "<</S/JavaScript/JS(app.alert\\(1\\))>>")
    d.xref_set_key(d.pdf_catalog(), "OpenAction", f"{js} 0 R")
    d.xref_set_key(p.xref, "AA", f"<</O {js} 0 R>>")
    d.save(path)
    again = pymupdf.open(path)
    again[0].insert_text((50, 210), "sonradan")
    again.saveIncr()


def test_sanitize(tmp_path):
    from core.pdf_document import write_pdf
    dirty_pdf(tmp_path / "k.pdf")
    source = load_source(tmp_path / "k.pdf")
    found = {t.key: t.count for t in security.inspect(source.doc, source.data)}
    assert all(found[k] for k in security.EVERY_TRACE if k != "thumbnails")
    write_pdf(source.refs(), source, tmp_path / "t.pdf", clean=set(security.EVERY_TRACE))
    out = load_source(tmp_path / "t.pdf")
    assert not any(t.count for t in security.inspect(out.doc, out.data))
    raw = everything(out.doc)
    for word in (b"GIZLI", b"SAYDAM", b"EKICERIK", b"alert", b"Yazan", b"Baska", b"Program"):
        assert word not in raw, word
    text = out.doc[0].get_text()
    assert all(w in text for w in ("gorunen", "acikkatman", "sonradan"))
    assert [a.info["content"] for a in out.doc[0].annots()] == ["gorunen not"]
    write_pdf(source.refs(), source, tmp_path / "s.pdf", clean={"javascript"})  # yalnızca seçilen
    some = {t.key: t.count for t in security.inspect(pymupdf.open(tmp_path / "s.pdf"))}
    assert not some["javascript"] and some["metadata"] and some["attachments"] and some["hidden_text"]


def test_password_strength_and_rights(tmp_path):
    from core.pdf_document import write_pdf
    assert [security.strength(p)[1] for p in ("", "1234", "aaaaaaaaaaaaaa", "kedi evde 7", "Kedi-Evde_72!yaz")] == [
        "", "Zayıf", "Zayıf", "Orta", "Güçlü"]
    source = load_source(make(tmp_path / "a.pdf", 1))
    write_pdf(source.refs(), source, tmp_path / "s.pdf", security.Protection("aç", allow_copy=False))
    locked = load_source(tmp_path / "s.pdf", "aç")
    assert not locked.owner and not locked.permits(security.COPY)  # açma parolası kısıtı aşamaz
    d = pymupdf.open(tmp_path / "s.pdf")
    d.authenticate("aç")
    assert "256" in d.metadata["encryption"] and "AES" in d.metadata["encryption"]


# ---------------------------------------------------------------- karşılaştırma

def versions(tmp):
    r = random.Random(5)
    words = ["".join(r.choice("abcdefghıijklmnoöprsştuüvyz") for _ in range(r.randint(3, 9))) for _ in range(500)]
    text = [r.choice(words) for _ in range(1500)]

    def build(ws, name, logo, extra):
        d = pymupdf.open()
        rows = [ws[i:i + 8] for i in range(0, len(ws), 8)]
        for n in range(0, len(rows), 40):
            if extra and len(d) == 2:
                d.new_page().insert_text((60, 80), "yepyeni bir sayfa")
            p = d.new_page()
            for i, row in enumerate(rows[n:n + 40]):
                p.insert_text((50, 100 + i * 15), " ".join(row), fontsize=9, fontname="F0", fontfile=FONT)
            if n == 0:
                p.draw_circle((500, 50), 20, color=(0, 0, 1), fill=(0, 0.4, 0.9) if logo else None)
        d.save(tmp / name)
        return str(tmp / name)
    new = list(text)
    new[100] = "DEĞİŞTİ"
    new[400:400] = ["EKLENEN", "SÖZ"]
    del new[1201:1204]
    return build(text, "eski.pdf", False, False), build(new, "yeni.pdf", True, True), text


def test_compare_engine(tmp_path):
    a, b, text = versions(tmp_path)
    old, new = load_source(a).refs(), load_source(b).refs()
    r = comparator.compare(old, new)
    assert r.pairs == [(0, 0), (1, 1), (None, 2), (2, 3), (3, 4), (4, 5)]
    seen = {(c.kind, c.text) for c in r.changes}
    assert ("added", "DEĞİŞTİ") in seen and ("removed", text[100]) in seen and ("added", "EKLENEN SÖZ") in seen
    assert ("added", "yepyeni bir sayfa") in seen and sum(c.kind == "visual" for c in r.changes) == 1
    assert sum(len(c.text.split()) for c in r.changes if c.kind == "removed") == 4
    logo = next(c for c in r.changes if c.kind == "visual").new_boxes[0]
    assert pymupdf.Rect(478, 28, 522, 72).contains(pymupdf.Point((logo[0] + logo[2]) / 2, (logo[1] + logo[3]) / 2))
    assert comparator.summary(r.of_pair((0, 0))) == "1 ekleme, 1 silme, 1 görsel fark"
    assert not comparator.compare(old, old).changes
    d = pymupdf.open(stream=comparator.report_bytes(r, old, new, ("eski.pdf", "yeni.pdf")))
    assert "Karşılaştırma Raporu" in d[0].get_text() and "DEĞİŞTİ" in d[1].get_text() and len(d) >= 4


def test_compare_rotated_boxes(tmp_path):
    from dataclasses import replace
    a, b, _ = versions(tmp_path)
    old, new = load_source(a).refs(), load_source(b).refs()
    new = [replace(p, rotation=90) for p in new]
    c = next(c for c in comparator.compare(old, new).changes if c.text == "DEĞİŞTİ")
    x0, y0, x1, y1 = c.new_boxes[0]
    image = comparator._gray(new[0], round(new[0].size[0]))
    assert image[int(y0):int(y1) + 1, int(x0):int(x1) + 1].min() < 150 and y1 - y0 > x1 - x0


def test_large_text_is_fast():
    import time
    r = random.Random(1)
    a = [str(r.randint(0, 9000)) for _ in range(120_000)]
    b = a[:50_000] + ["X"] * 5 + a[50_000:90_000] + a[90_100:]
    start = time.time()
    gaps = comparator.differences(a, b)
    assert time.time() - start < 15
    assert sum(j - i for i, j, _, _ in gaps) == 100 and sum(j - i for _, _, i, j in gaps) == 5


def test_compare_view(win, tmp_path, monkeypatch):  # noqa: F811
    a, b, _ = versions(tmp_path)
    win.open_paths([a])
    win._compare()
    view = win.compare
    view.resize(1320, 820)
    assert view.documents[0].title == "eski.pdf" and not view.report_button.isEnabled()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(b)])
    view.dropEvent(QDropEvent(QPointF(800, 400), Qt.DropAction.CopyAction, mime, L, NONE))
    for _ in range(200):
        wait(50)
        if view.result:
            break
    wait(500)
    left, right = view.canvases
    assert "değişiklik var" in view.status.text() and view.tree.topLevelItemCount() == 4
    view.grab().save(str(tmp_path.parent / "yanyana.png"))
    left.verticalScrollBar().setValue(left._tops[3] + 100)  # eskide 4. sayfa, yenide 5.
    assert right._page_at(right.verticalScrollBar().value() + 200) == 4
    right.set_zoom(1.5)
    assert left.zoom == pytest.approx(1.5) and left.verticalScrollBar().value() > 0
    head = view.tree.topLevelItem(1)
    assert head.text(0).startswith("Sayfa 2")
    view._jump(head.child(0))
    assert right.current is not None and right._page_at(right.verticalScrollBar().value() + 250) == 1
    view.set_mode("overlay")
    for _ in range(100):
        wait(50)
        if view.overlay.pictures:
            break
    wait(200)
    view.grab().save(str(tmp_path.parent / "bindirme.png"))
    assert view.modes["overlay"].isChecked()
    view._make_report()
    assert win.view.document.title == "yeni - karşılaştırma.pdf" and len(win.view.document.pages) >= 4
    view.swap()
    wait(50)
    assert [d.title for d in view.documents] == ["yeni.pdf", "eski.pdf"]
    for _ in range(200):
        wait(50)
        if view.result:
            break
    assert view.result and view.report_button.isEnabled()
    view._compare()
    view._cancel()
    assert view.again.isVisible()  # iptalden sonra tek düğmeyle yeniden başlar
    view.again.click()
    view.start_new()  # sürerken bile baştan başlanabilir
    assert view.documents == [None, None] and view.slots[0].currentIndex() == 0 and not view.new_button.isEnabled()
    assert view.tree.topLevelItemCount() == 0 and not view.swap_button.isEnabled()
    view.open_path(0, a)
    view.open_path(1, a)
    for _ in range(200):
        wait(50)
        if view.result:
            break
    assert "fark yok" in view.status.text()
    assert win.preview_bar.isVisible() and not win.preview_bar.overwrite.isVisible()
    view.close()
    wait(50)
    assert win.compare is None


# ---------------------------------------------------------------- ağ

def test_only_updater_touches_the_network():
    word = re.compile(r"^\s*(?:import|from)\s+(requests|urllib\.request|http|socket|ftplib|PySide6\.QtNetwork)", re.M)
    users = [p.name for folder in ("core", "ui") for p in (ROOT / folder).glob("*.py")
             if word.search(p.read_text(encoding="utf-8"))]
    # instance.py yalnızca bu bilgisayardaki açık pencereyle konuşur (QLocalSocket), ağa çıkmaz
    assert set(users) <= {"updater.py", "selftest.py", "instance.py"}
    local = (ROOT / "ui" / "instance.py").read_text(encoding="utf-8")
    assert "from PySide6.QtNetwork import QLocalServer, QLocalSocket\n" in local and "Tcp" not in local


@pytest.mark.parametrize("width", [1080, 1440, 1700])
def test_every_function_is_on_top(win, tmp_path, monkeypatch, width):  # noqa: F811
    """Hiçbir işlev başka bir menünün içinde saklı değil."""
    win.open_paths([make(tmp_path / "A.pdf")])
    win.resize(width, 700)
    wait(80)
    assert win.ribbon.layout().sizeHint().width() <= win.width() == width  # hiçbir düğme kesilmez
    names = {b.accessibleName() for b in win.big.values() if b.isVisible()}
    assert {"Böl", "Toplu Karartma", "Derin Temizlik", "Şifrele / Kilit Aç", "Simge / Alan Kapat", "İki PDF Karşılaştır",
            "Toplu İşlem", "Tarayıcıdan Al", "Filigran ve Numara", "Form Doldur", "Taranmışı Metne Çevir", "Paylaş", "Farklı Kaydet"} <= names
    opened = []
    monkeypatch.setattr(win, "_security", opened.append)
    for key in ("lock", "redact", "clean", "everywhere"):
        win.big[key].click()
    assert opened == ["encrypt", "redact", "clean"] and win.view.reader.canvas.tool == "area"
    win.big["compare"].click()
    assert win.compare.isVisible() and win.compare.documents[0].title == "A.pdf"
    win.compare.close()


def utf16(text):
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


@pytest.mark.parametrize("kind", ["span", "tree", "twice"])
def test_hidden_copies_are_removed_too(tmp_path, kind):
    """Word ve PowerPoint görünen yazının kopyasını etiketlerde de saklar."""
    d = pymupdf.open()
    p = d.new_page()
    for _ in range(2 if kind == "twice" else 1):
        p.insert_text((50, 60), "Sezai Karakoç kitabı", fontname="F0", fontfile=FONT, fontsize=14)
    x = p.get_contents()[0]
    if kind == "span":
        d.update_stream(x, f"/Span <</ActualText{utf16('Sezai Karakoç kitabı')}>> BDC\n".encode() + d.xref_stream(x) + b"\nEMC")
    if kind == "tree":
        root, item = d.get_new_xref(), d.get_new_xref()
        d.update_object(root, f"<</Type/StructTreeRoot/K {item} 0 R>>")
        d.update_object(item, f"<</Type/StructElem/S/P/P {root} 0 R/T{utf16('Sezai Karakoç')}>>")
        d.xref_set_key(d.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
    d.save(tmp_path / "h.pdf")
    source = load_source(tmp_path / "h.pdf")
    result = redactor.scan(source.refs(), source, [], ["sezai karakoç"])
    done = redactor.apply(result, result.matches)
    out = pymupdf.open(stream=done.data)
    assert not done.left and "kitabı" in out[0].get_text() and "Karako" not in out[0].get_text()
    assert "Karako".encode("utf-16-be").hex().upper().encode() not in everything(out).upper()


def test_leftover_only_warns(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([secret_pdf(tmp_path / "g.pdf")])
    monkeypatch.setattr(redactor, "remains", lambda doc, secret: ["2. sayfadaki bağlantı adresi"] if secret == ID else [])

    def fill(dialog):
        dialog.scan_button.click()
        dialog.redact_button.click()
        return dialog.result()
    monkeypatch.setattr(mw.SecurityDialog, "exec", fill)
    win._security("redact")
    assert win.view.document.title == "g_karartilmis.pdf" and ID in win.preview_bar.warning.text()
    assert "2. sayfadaki" in win.preview_bar.warning.text() and "görünmeyen" in win.preview_bar.warning.text()
    assert win.preview_bar.warning.isVisible() and ID not in win.view.document.base.doc[0].get_text()


def test_link_addresses_and_private_copies(tmp_path):
    d = pymupdf.open()
    for _ in range(3):
        p = d.new_page()
        p.insert_text((400, 700), "/mtobilgi", fontsize=14)
        for i, u in enumerate(("https://www.youtube.com/c/MTObilgi", "https://x.com/mtobilgi", "https://ornek.com/kalsin")):
            p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(300 + i * 20, 690, 318 + i * 20, 705), "uri": u})
        private = d.get_new_xref()
        d.update_object(private, "<</Gizli(mtobilgi)>>")
        d.xref_set_key(p.xref, "PieceInfo", f"<</App<</Private {private} 0 R>>>>")
    action = d.get_new_xref()
    d.update_object(action, "<</S/URI/URI(kalan)/Next<</S/URI/URI(http://mtobilgi.com)>>>>")
    d.xref_set_key(d.pdf_catalog(), "Ek", f"{action} 0 R")
    d.save(tmp_path / "b.pdf")
    source = load_source(tmp_path / "b.pdf")
    result = redactor.scan(source.refs(), source, [], ["mtobilgi"])
    done = redactor.apply(result, result.matches)
    out = pymupdf.open(stream=done.data)
    assert not done.left and b"mtobilgi" not in everything(out).lower()
    assert [link["uri"] for link in out[0].get_links()] == ["https://ornek.com/kalsin"]
    places = redactor.remains(source.doc, "mtobilgi")  # silinmemiş olsaydı yerini söylerdi
    assert "2. sayfadaki yazı" in places and "3. sayfadaki bağlantı adresi" in places


@pytest.mark.parametrize("rotation", [0, 90])
def test_page_color_leaves_no_ghost(tmp_path, rotation):
    """Gölgeli yazı ve renkli zemin: sayfa rengiyle kapatınca ne yazı ne gölgesi seçilir."""
    from PIL import ImageFilter
    d = pymupdf.open()
    p = d.new_page(width=600, height=600)
    p.draw_rect((0, 400, 600, 600), fill=(0.08, 0.46, 0.56), color=None)
    shadow = Image.new("RGBA", (400, 80), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((10, 10), "mtobilgi", fill=(0, 0, 0, 255), font_size=50)
    b = io.BytesIO()
    shadow.filter(ImageFilter.GaussianBlur(3)).save(b, "PNG")
    p.insert_image((300, 480, 500, 520), stream=b.getvalue())
    p.insert_text((305, 508), "mtobilgi", fontname="F0", fontfile=FONT, fontsize=25, color=(1, 1, 1))
    p.insert_text((60, 100), "mtobilgi üstte", fontname="F0", fontfile=FONT, fontsize=25)
    p.set_rotation(rotation)
    d.save(tmp_path / "c.pdf")
    source = load_source(tmp_path / "c.pdf")
    result = redactor.scan(source.refs(), source, [], ["mtobilgi"])
    done = redactor.apply(result, result.matches, black=False)
    out = pymupdf.open(stream=done.data)
    assert not done.left and "mtobilgi" not in out[0].get_text() and "üstte" in out[0].get_text()
    from core.editor_engine import PageText
    for m, want in zip(result.matches, ((255, 255, 255), (20, 117, 143)) if result.matches[0].first == 0 else
                       ((20, 117, 143), (255, 255, 255))):
        box = PageText(source.refs()[0]).boxes(m.first, m.last)[0][1]
        pix = out[0].get_pixmap(clip=pymupdf.Rect(*box.adjusted(1, 3, -1, -3).getCoords()) if not rotation
                                else pymupdf.Rect(*box.adjusted(3, 1, -3, -1).getCoords()))
        seen = {pix.pixel(x, y) for x in range(pix.width) for y in range(pix.height)}
        close = min((255, 255, 255), (20, 117, 143), key=lambda c: abs(c[0] - next(iter(seen))[0]))
        assert all(max(abs(a - b) for a, b in zip(c, close)) <= 6 for c in seen), (want, seen)
