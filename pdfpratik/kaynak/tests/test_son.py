"""Bul ve Değiştir, damga, tam ekran, belge bilgileri, boy eşitleme, resim çıkarma."""
import io
import sys
from dataclasses import replace
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import Qt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import editor_engine as ee, replacer, resize  # noqa: E402
from core.pdf_document import load_source, pdf_bytes  # noqa: E402
from tests.test_ui import app, make, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402


def letter(path, turn=0):
    font, bold = ee.font_file("Arial", False, False), ee.font_file("Arial", True, False)
    d = pymupdf.open()
    for n in range(2):
        p = d.new_page()
        for y, text in ((100, "Sayın Ahmet Yılmaz, IŞIK Ltd. adına yazıyoruz."), (120, "Ahmet Bey ile görüştük. Ahmet geldi."),
                        (140, "Ahmetler burada, ışık açık."), (160, "En uzun satır budur ve sayfanın sağ kenarına kadar böyle gider.")):
            p.insert_text((60, y), text, fontsize=12, fontname="R", fontfile=font, color=(0.1, 0.1, 0.5))
        w = pymupdf.TextWriter(p.rect)
        _, at = w.append((60, 200), "Müdür: ", font=pymupdf.Font(fontfile=bold), fontsize=12)
        w.append(at, "Ahmet Yılmaz imzaladı", font=pymupdf.Font(fontfile=font), fontsize=12)
        w.write_text(p)
        p.set_rotation(turn)
    d.save(path)
    return str(path)


def text_after(source, hits, new):
    pages = []
    for ref in source.refs():
        mine = [replace(h, uid=ref.uid) for h in hits if h.page == ref.index]
        pages.append(replace(ref, edits=replacer.edits_for(ref, mine, new), look=10 ** 9 + ref.index))
    return pymupdf.open(stream=pdf_bytes(pages, source))


def lines(page):
    """Satırlar, gözün gördüğü sırayla."""
    rows = {}
    for x0, _, _, y1, word, *_ in page.get_text("words"):
        key = next((k for k in rows if abs(k - y1) < 5), y1)
        rows.setdefault(key, []).append((x0, word))
    return [" ".join(w for _, w in sorted(rows[k])) for k in sorted(rows)]


def test_find_words(tmp_path):
    source = load_source(letter(tmp_path / "A.pdf"))
    pages = source.refs()
    assert len(replacer.find(pages, "ahmet", whole=True)) == 8 and len(replacer.find(pages, "ahmet")) == 10
    assert not replacer.find(pages, "ahmet", case=True) and len(replacer.find(pages, "Ahmet  Yılmaz")) == 4
    assert len(replacer.find(pages, "ışık")) == 4 and len(replacer.find(pages, "IŞIK", case=True)) == 2  # Türkçe ı / I
    hit = replacer.find(pages, "Ltd.")[0]
    assert [h.text for h in replacer.find(pages, "met")] == []  # kelimenin ortası bulunmaz
    assert hit.before.endswith("IŞIK ") and hit.after.startswith(" adına") and not replacer.find(pages, "  ")


@pytest.mark.parametrize("new", ["Ali", "Abdurrahman", ""])
def test_replace_keeps_the_rest(tmp_path, new):
    source = load_source(letter(tmp_path / "A.pdf"))
    hits = replacer.find(source.refs(), "Ahmet", whole=True)
    out = text_after(source, hits, new)
    for page in out:
        got = lines(page)
        assert "Sayın Ahmet Yılmaz, IŞIK Ltd. adına yazıyoruz.".replace("Ahmet", new).replace("  ", " ") in got[0]
        assert " ".join(f"{new} Bey ile görüştük. {new} geldi.".split()) in " ".join(got) and "Ahmetler burada" in " ".join(got)
        assert "Ahmet " not in page.get_text().replace("Ahmetler", "")
        spans = [s for b in page.get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"] if s["text"].strip()]
        assert max(s["bbox"][2] for s in spans) < 595 - 20
        if new:
            mine = next(s for s in spans if new in s["text"])
            assert abs(mine["size"] - 12) < 3.7 and "Arial" in mine["font"] or "Liberation" in mine["font"]
        for a in spans:  # hiçbir yazı ötekinin üstüne binmez
            for b in spans:
                r = pymupdf.Rect(a["bbox"]) & pymupdf.Rect(b["bbox"])
                assert a is b or r.is_empty or r.width < 2 or r.height < 6, (a["text"], b["text"])


def test_turned_text_is_left_alone(tmp_path):
    turned = load_source(letter(tmp_path / "A.pdf", 90))
    hits = replacer.find(turned.refs(), "Ahmet", whole=True)
    assert hits and all(h.turned for h in hits) and not replacer.edits_for(turned.refs()[0], hits, "Ali")


def test_case_follows_the_place():
    for old, new in (("HAVALİMANI", "HAVAALANI"), ("Havalimanı", "Havaalanı"), ("havalimanı", "havaalanı")):
        for needle, typed in (("Havalimanı", "Havaalanı"), ("havalimanı", "havaalanı"), ("HAVALİMANI", "HAVAALANI")):
            if old == "HAVALİMANI" or typed != "HAVAALANI":
                assert replacer.cased(old, needle, typed) == new
    assert replacer.cased("Türkiye", "türkiye", "TC") == "TC" and replacer.cased("A", "A", "b") == "b"


def scanned_letter(path, turn=0):
    """Hafif eğik, gürültülü tarama; içinde eski ve yanlış bir görünmez yazı katmanı da var."""
    import numpy
    d = pymupdf.open()
    p = d.new_page()

    def put(x, y, text, size=12, bold=False):
        p.insert_text((x, y), text, fontsize=size, fontname="B" if bold else "R", fontfile=ee.font_file("Times New Roman", bold, False))
    put(150, 80, "İSTANBUL HAVALİMANI", 18, True)
    put(140, 102, "GİRİŞ KARTLARI YÖNERGESİ", 18, True)
    p.draw_rect((100, 55, 480, 112))
    for n in range(8):
        put(70, 150 + 36 * n, f"Madde ({n + 1})", 12, True)
        put(130, 150 + 36 * n, "İstanbul Havalimanı Şube Müdürlüğü ve havalimanında çalışan personel.")
        put(70, 164 + 36 * n, "Bu yönerge Havalimanı’nda geçerlidir, sayın Ahmet Yılmaz.")
    shot = p.get_pixmap(dpi=200)
    im = Image.frombytes("RGB", (shot.width, shot.height), shot.samples).rotate(0.3, fillcolor="white", resample=Image.BICUBIC)
    a = numpy.asarray(im).astype(float) * 0.88 + 18 + numpy.random.default_rng(1).normal(0, 6, (im.height, im.width, 3))
    b = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).rotate(turn, expand=True).save(b, "JPEG", quality=75)
    out = pymupdf.open()
    q = out.new_page(width=595 if not turn else 842, height=842 if not turn else 595)
    q.insert_image(q.rect, stream=b.getvalue())
    q.insert_text((150, 80), "lSTANBUL HAVALIMANl", render_mode=3)
    q.set_rotation(turn)
    out.save(path)
    return str(path)


@pytest.mark.parametrize("turn", [0, 90])
def test_replace_in_scan(tmp_path, turn):
    source = load_source(scanned_letter(tmp_path / "T.pdf", turn))
    hits = [h for h in replacer.find(source.refs(), "Havalimanı") if not h.near]
    assert len(hits) == 25 and len(replacer.find(source.refs(), "havalimani")) >= 25  # ı yerine i yazılsa da
    ref = source.refs()[0]
    look = {replacer.fold(w.text.strip(".,")): w for w in hits[0].spot.page.words}
    assert hits[0].spot.page.family == "Times New Roman" and look["yonergesi"].bold and not look["ahmet"].bold
    assert abs(look["yonergesi"].size - 18) < 1 and abs(look["ahmet"].size - 12) < 0.7
    done = replace(ref, edits=replacer.edits_for(ref, hits, "Havaalanı", "Havalimanı"), look=10 ** 9 + 50 + turn)
    texts = [e for e in done.edits if isinstance(e, ee.TextEdit)]
    assert sum(isinstance(e, ee.RedactEdit) for e in done.edits) == 1  # sayfanın resmi bir kez işlenir
    saved = pdf_bytes([done], source)
    photo = max(pymupdf.open(stream=saved)[0].get_images(), key=lambda i: i[2] * i[3])
    assert photo[8] == "DCTDecode" and len(saved) < 3 * len(source.data)  # tarama sıkıştırılmış kalır
    assert [t.text for t in texts].count("HAVAALANI") == 1 and [t.text for t in texts].count("havaalanında") == 8
    assert sum(t.text.startswith("Havaalanı") and t.text.endswith("nda") for t in texts) == 8
    assert all(t.bold == (t.text == "HAVAALANI") for t in texts)
    # sonuç yeniden okununca eski kelime hiç yoktur, komşu kelimeler sağlamdır
    from core import scan_text
    page = scan_text.read(load_source(_saved(tmp_path, done, source)).refs()[0])
    text = " ".join(w.text for w in page.words)
    assert "limanı" not in text.lower() and text.count("Müdürlüğü") == 8 and text.count("Yılmaz") == 8 and "HAVAALAN" in text


def _saved(tmp_path, ref, source):
    path = tmp_path / "sonuc.pdf"
    path.write_bytes(pdf_bytes([ref], source))
    return str(path)


def test_replace_window(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([letter(tmp_path / "A.pdf")], "annotate")
    doc = win.view.document

    def fill(d):
        d.show()
        assert not d.go.isEnabled()
        d.old_edit.setText("Ahmet")
        d.new_edit.setText("Ali")
        d.whole.setChecked(False)
        d.search()
        assert d.list.count() == 8 and "8 Yeri Değiştir" in d.go.text()
        d.list.item(0).setCheckState(Qt.CheckState.Unchecked)
        d.go.click()
        return d.result()
    monkeypatch.setattr(mw.ReplaceDialog, "exec", fill)
    win.view.reader.toolbar.buttons["swap"].click()
    assert len(replacer.find(doc.pages, "Ali", whole=True)) == 7 and len(replacer.find(doc.pages, "Ahmet", whole=True)) == 1
    win._undo()
    assert not doc.dirty  # tek geri almada hepsi döner


def test_seal_asks_pages_and_place(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 4)], "annotate")
    wait(50)
    doc, canvas = win.view.document, win.view.reader.canvas

    def fill(d):
        d.show()
        assert d.edit.text() == "ONAYLANDI" and not d.preview.pixmap().isNull() and d.picker.isVisible()
        assert d.picker.pages() == [0]
        d.ready["ÖDENDİ"].click()
        assert d.ready["ÖDENDİ"].isChecked() and not d.ready["ONAYLANDI"].isChecked()
        d.edit.setText("")
        assert not d.go.isEnabled()
        d.edit.setText("TESLİM ALINDI")
        d.picker.typed.setChecked(True)
        assert not d.go.isEnabled()
        d.picker.edit.setText("1, 3-4")
        d._show()
        assert "3 Sayfaya Koy" in d.go.text()
        d.go.click()
        return d.result()
    monkeypatch.setattr(mw.SealDialog, "exec", fill)
    win.view.reader.toolbar.buttons["seal"].click()
    assert [len(p.edits) for p in doc.pages] == [1, 0, 1, 1]
    e, ref = doc.pages[0].edits[0], doc.pages[0]
    im = Image.open(io.BytesIO(e.data))
    assert im.mode == "RGBA" and im.getpixel((im.width // 2, 2))[3] == 0 and e.width > e.height
    assert e.x + e.width > ref.size[0] * 0.85 and e.y + e.height > ref.size[1] * 0.85  # sağ alt
    assert canvas.picked == (ref.uid, 0)
    win._undo()
    assert not doc.dirty


def test_spread_to_other_pages(win, tmp_path, monkeypatch):  # noqa: F811
    d = pymupdf.open()
    for w, h, turn in ((595, 842, 0), (595, 842, 0), (842, 1191, 0), (595, 842, 90)):
        d.new_page(width=w, height=h).set_rotation(turn)
    d.save(tmp_path / "A.pdf")
    win.open_paths([str(tmp_path / "A.pdf")], "annotate")
    wait(50)
    doc, reader = win.view.document, win.view.reader
    b = io.BytesIO()
    Image.new("RGBA", (200, 100), (200, 0, 0, 255)).save(b, "PNG")
    reader.canvas.place_image(b.getvalue())
    wait(20)
    assert reader.object_bar.spread.isVisible()
    monkeypatch.setattr(mw.SpreadDialog, "exec", lambda q: q.go.isEnabled() and not q.picker.this.isVisible())
    reader.object_bar.spread.click()
    assert [len(p.edits) for p in doc.pages] == [1] * 4
    first = doc.pages[0].edits[0]
    where = [ee.Mapper(p, 1).to_screen(ee.bounds(p.edits[0])) for p in doc.pages]
    for p, r in zip(doc.pages, where):
        assert abs(r.x() / (p.size[0] - r.width()) - where[0].x() / (595 - where[0].width())) < 0.01
        assert abs(r.width() - first.width) < 0.5 and r.bottom() < p.size[1] + 1
    out = pymupdf.open(stream=pdf_bytes(doc.pages, doc.base))
    for page, r in zip(out, where):
        assert page.get_pixmap().pixel(round(r.center().x()), round(r.center().y()))[0] > 150
        assert page.get_pixmap().pixel(round(r.center().x()), round(r.center().y()))[1] < 60
    win._undo()
    assert [len(p.edits) for p in doc.pages] == [1, 0, 0, 0]


def test_full_screen_and_back(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 3)], "annotate")
    reader = win.view.reader
    win.full_button.click()
    assert win.isFullScreen() and not win.ribbon.isVisible() and not win.top_bar.isVisible() and not reader.column.isVisible()
    assert win._leave.isVisible() and reader.canvas.x() == 0 and win.view.mode == "read"
    reader.canvas.step_page(1)
    win._full_screen()
    wait(30)
    assert not win.isFullScreen() and win.ribbon.isVisible() and win.top_bar.isVisible() and reader.column.isVisible()
    assert win.view.mode == "annotate" and not win._leave.isVisible() and not win._leave_key.isEnabled()
    win.show_home()
    win._full_screen()
    assert not win.isFullScreen()  # Ana Sayfa'da işe yaramaz


def test_document_info(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 2)])

    def fill(d):
        d.show()
        assert not d.go.isEnabled()
        d.edits["title"].setText("Yıllık Rapor")
        d.edits["author"].setText("Ayşe Örnek")
        d.go.click()
        return d.result()
    monkeypatch.setattr(mw.InfoDialog, "exec", fill)
    win._info()
    assert len(win.views) == 2 and win.view.document.preview  # önce gösterilir
    meta = pymupdf.open(stream=win.view.document.base.data).metadata
    assert meta["title"] == "Yıllık Rapor" and meta["author"] == "Ayşe Örnek"


def test_equal_sizes(win, tmp_path, monkeypatch):  # noqa: F811
    d = pymupdf.open()
    for w, h, turn in ((595, 842, 0), (400, 400, 0), (842, 1191, 0), (1000, 600, 0), (842, 595, 90)):
        p = d.new_page(width=w, height=h)
        p.insert_text((60, 60), f"en {w}")
        p.set_rotation(turn)
    d[2].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(100, 100, 300, 200), "page": 0, "to": pymupdf.Point(0, 0)})
    d.set_toc([[1, "Üçüncü", 3]])
    d.save(tmp_path / "A.pdf")
    win.open_paths([str(tmp_path / "A.pdf")], "edit")
    monkeypatch.setattr(mw.EqualDialog, "exec", lambda q: q.go.isEnabled() and "3 sayfa" in q.note.text())
    win.view.desk.equal_button.click()
    out = pymupdf.open(stream=win.view.document.base.data)
    assert [(round(p.rect.width), round(p.rect.height)) for p in out] == [(595, 842)] * 3 + [(842, 595), (595, 842)]
    assert all("en" in p.get_text() for p in out) and out.get_toc() == [[1, "Üçüncü", 3]]
    box = out[2].get_links()[0]["from"]
    assert abs(box.x0 - 100 * 595 / 842) < 2 and win.view.document.preview


def test_take_pictures(win, tmp_path, monkeypatch):  # noqa: F811
    d = pymupdf.open()
    clear = Image.new("RGBA", (90, 60), (0, 0, 255, 120))
    for im in (Image.new("RGB", (300, 200), "red"), clear, Image.new("RGB", (10, 10), "green")):
        b = io.BytesIO()
        im.save(b, "PNG")
        p = d.new_page()
        p.insert_image((50, 50, 250, 200), stream=b.getvalue())
        p.insert_image((50, 250, 250, 400), stream=b.getvalue())
    d.save(tmp_path / "A.pdf")
    win.open_paths([str(tmp_path / "A.pdf")])
    shown = []
    monkeypatch.setattr(win, "_show_files", lambda files, note="": shown.extend(files))
    win.convert_menu.actions()[-1].trigger()
    assert len(shown) == 2 and Image.open(shown[0]).size == (300, 200)  # tekrar ve minik simge alınmaz
    assert Image.open(shown[1]).mode == "RGBA" and Image.open(shown[1]).getpixel((5, 5))[3] == 120
    assert resize.differs((595, 842), (600, 842))


def test_home_shows_developer(win):  # noqa: F811
    from core.version import APP_VERSION, DEVELOPER_NAME
    from ui.theme import theme
    text = win.home.credit.text()
    assert DEVELOPER_NAME in text and f"Sürüm {APP_VERSION}" in text and "mailto:" in text
    theme.apply("dark")
    assert win.home.credit.text() != text  # bağlantı rengi temayla değişir
    theme.apply("light")
