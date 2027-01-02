"""Faz 2 sonu, Faz 3 ve Faz 4: çevirme, sıkıştırma, güvenlik, imza, OCR, güncelleme."""
import io
import shutil
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import compressor, editor_engine as ee, ocr, security, signatures  # noqa: E402
from core.pdf_document import PdfDocument, load_source, pdf_bytes, write_pdf  # noqa: E402
from core.search import find_on_page  # noqa: E402
from tests.test_ui import L, NONE, app, make, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402

FONT = next((f for f in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
             if Path(f).exists()), None)
LINES = ["Çalışma süresince ölçülen değerler", "öngörülen ışık şiddetinin üzerinde", "İğdır ve Şırnak şubeleri incelendi"]


def scan(path, turn=0, noise=True):
    d = pymupdf.open()
    p = d.new_page()
    p.insert_font(fontname="F", fontfile=FONT)
    for i, t in enumerate(LINES):
        p.insert_text((70, 120 + i * 30), t, fontname="F", fontsize=16)
    pix = p.get_pixmap(dpi=200)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    if turn:
        im = im.rotate(-turn, expand=True)
    out = pymupdf.open()
    q = out.new_page(width=im.width * 72 / 200, height=im.height * 72 / 200)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    q.insert_image(q.rect, stream=b.getvalue())
    out.save(path)
    return str(path)


@pytest.mark.skipif(not shutil.which("soffice") and sys.platform != "win32", reason="Office yok")
def test_office_to_pdf(tmp_path):
    import docx
    import openpyxl
    d = docx.Document()
    d.add_paragraph("Türkçe ğüşıİöç belge")
    d.save(tmp_path / "a.docx")
    b = openpyxl.Workbook()
    b.active["A1"] = "Şerit"
    b.save(tmp_path / "b.xlsx")
    word, sheet = load_source(tmp_path / "a.docx"), load_source(tmp_path / "b.xlsx")
    assert "ğüşıİöç" in word.doc[0].get_text() and "Şerit" in sheet.doc[0].get_text()


@pytest.mark.parametrize("turn", [0, 90, 180])
def test_ocr(tmp_path, turn):
    path = scan(tmp_path / "t.pdf", turn)
    doc = PdfDocument(load_source(path), path=path)
    if turn:
        doc.rotate([doc.pages[0].uid], 360 - turn)  # kullanıcı sayfayı düzeltti
    assert ocr.looks_scanned(doc.pages)
    before = render_page(doc.pages[0])
    doc.set_edits(doc.pages[0].uid, [ocr.recognize(doc.pages[0])])
    ref = doc.pages[0]
    assert render_page(ref) == before  # görünüm hiç değişmedi
    hits = find_on_page(ref, "ışık")
    assert len(hits) == 1
    m = ee.Mapper(ref, 1)
    at = m.to_screen(hits[0])
    assert abs(at.center().y() - 145) < 6 and 140 < at.left() < 175
    write_pdf(doc.pages, doc.base, tmp_path / "o.pdf")
    out = pymupdf.open(tmp_path / "o.pdf")
    assert "şubeleri" in out[0].get_text() and not ocr.looks_scanned(PdfDocument(load_source(tmp_path / "o.pdf")).pages)
    import docx
    from core.exporter import export
    export(doc.pages, doc.base, tmp_path / "o.docx", "docx", lambda *a: None)
    xml = docx.Document(tmp_path / "o.docx").element.xml
    assert "Şırnak" in xml or "ırnak" in xml


def render_page(ref):
    from core.renderer import render
    image = render(*ref.view, 300)
    return bytes(image.constBits())


def noisy(path, **save):
    d = pymupdf.open()
    im = Image.effect_noise((1800, 1200), 40).convert("RGB")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=95)
    for _ in range(2):
        p = d.new_page()
        p.insert_image((50, 50, 545, 380), stream=b.getvalue())
        p.insert_text((50, 420), "metin kalmali")
    d.save(path, **save)
    return path


@pytest.mark.parametrize("locked", [False, True])
def test_compress(tmp_path, locked):
    kw = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="p", owner_pw="p") if locked else {}
    src = load_source(noisy(tmp_path / "a.pdf", **kw), "p" if locked else None)
    data = pdf_bytes(src.refs(), src)
    sizes = []
    for level in (100, 80, 50, 20, 0):
        out = compressor.compress(data, src.password, src.protected, level)[0]
        sizes.append(len(out))
        d = pymupdf.open(stream=out)
        assert bool(d.needs_pass) == locked
        if locked:
            assert d.authenticate("p")
        assert "metin kalmali" in d[1].get_text() and len(d) == 2
    assert sizes[4] < sizes[3] < sizes[2] < sizes[1] <= sizes[0] and sizes[4] < len(data) / 8


def test_encrypt_permissions_unlock_clean(tmp_path):
    d = pymupdf.open(make(tmp_path / "a.pdf", 2))
    d.set_metadata({"author": "Gizli Yazar", "title": "Başlık"})
    d.set_xml_metadata("<x>Gizli Yazar</x>")
    d.save(tmp_path / "b.pdf")
    src = load_source(tmp_path / "b.pdf")
    assert dict(security.describe_metadata(src.doc))["Yazar"] == "Gizli Yazar"
    write_pdf(src.refs(), src, tmp_path / "c.pdf", clean=True)
    clean = pymupdf.open(tmp_path / "c.pdf")
    assert not security.describe_metadata(clean) and "A1" in clean[0].get_text()
    assert b"Gizli" not in b"".join(clean.xref_object(i).encode() for i in range(1, clean.xref_length()))
    write_pdf(src.refs(), src, tmp_path / "s.pdf", security.Protection("aç", "yönetici", allow_copy=False))
    e = pymupdf.open(tmp_path / "s.pdf")
    assert e.needs_pass and e.authenticate("aç") == 2
    locked = load_source(tmp_path / "s.pdf", "aç")
    assert locked.permits(security.PRINT) and not locked.permits(security.COPY) and not locked.owner
    assert not locked.unlock("aç") and not locked.permits(security.COPY)
    assert locked.unlock("yönetici") and locked.permits(security.COPY)
    write_pdf(locked.refs(), locked, tmp_path / "k.pdf", security.Protection())
    free = pymupdf.open(tmp_path / "k.pdf")
    assert not free.needs_pass and not free.metadata["encryption"] and "A2" in free[1].get_text()


def test_signature_photo_and_place(tmp_path):
    photo = Image.new("RGB", (900, 600), (236, 233, 225))
    ImageDraw.Draw(photo).line([(200, 400), (400, 200), (600, 380)], fill=(30, 40, 140), width=14)
    photo.save(tmp_path / "f.jpg", quality=80)
    png = signatures.from_photo(tmp_path / "f.jpg")
    im = Image.open(io.BytesIO(png))
    assert im.mode == "RGBA" and im.size[0] < 460 and im.getpixel((3, 3))[3] < 20
    src = load_source(make(tmp_path / "a.pdf", 1))
    for angle in (0, 90, 180, 270):
        doc = PdfDocument(src)
        if angle:
            doc.rotate([doc.pages[0].uid], angle)
        ref = doc.pages[0]
        p = ee.Mapper(ref, 1).to_page(QPointF(200, 300))
        half = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
        ImageDraw.Draw(half).rectangle((0, 0, 99, 99), fill=(255, 0, 0, 255))  # yalnızca sol yarı
        b = io.BytesIO()
        half.save(b, "PNG")
        doc.set_edits(ref.uid, [ee.ImageEdit(p.x(), p.y(), 100, 50, b.getvalue(), ref.rotation)])
        from ui.printing import page_image
        shot = page_image(doc.pages[0], doc.pages[0].size[0], False)
        inside, right = shot.pixelColor(225, 325), shot.pixelColor(275, 325)
        assert (inside.red(), inside.green()) == (255, 0) and right.green() == 255, angle


def test_ui_sign_ocr_compress(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([scan(tmp_path / "T.pdf")])
    wait(600)
    view = win.view
    assert not view.reader.banner.isHidden()
    win._ocr()
    assert view.reader.banner.isHidden() and "tanındı" in win.toast.text() and view.document.dirty
    win._sign()
    drawer = view.reader.drawer
    assert view.mode == "annotate" and not drawer.isHidden()
    ImagePath = tmp_path / "i.png"
    im = Image.new("RGB", (300, 150), "white")
    ImageDraw.Draw(im).ellipse((50, 30, 250, 120), outline=(200, 0, 0), width=8)
    im.save(ImagePath)
    drawer.add_photo(ImagePath)
    data = signatures.saved()[0].read_bytes()
    from ui.signature_drawer import MIME
    c = view.reader.canvas
    mime = QMimeData()
    mime.setData(MIME, data)
    pos = c.mapper(view.document.pages[0].uid).to_screen(QPointF(300, 400))
    c.dropEvent(QDropEvent(pos, Qt.DropAction.CopyAction, mime, L, NONE))
    e = c.picked_edit()
    assert isinstance(e, ee.ImageEdit) and abs(ee.bounds(e).center().x() - 300) < 2
    assert abs(e.width / e.height - Image.open(io.BytesIO(data)).width / Image.open(io.BytesIO(data)).height) < 0.05
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda s, t, st, f, sel, o: (str(tmp_path / "K"), sel))

    def run(dialog):
        for _ in range(100):
            wait(100)
            if dialog.slider.value() in dialog.results and dialog.right.image:
                break
        dialog.slider.setValue(5)
        for _ in range(100):
            if 5 in dialog.results and not dialog.right.stale:
                break
            wait(100)
        assert dialog.go.isEnabled() and "→" in dialog.sizes.text() and dialog.right.image
        dialog.go.click()
        return dialog.result()
    monkeypatch.setattr(mw.CompressPanel, "exec", run)
    win._compress()
    assert win.view.document.preview and win.preview_bar.isVisible() and "→" in win.preview_bar.text.text()
    win.preview_bar.save_as.click()
    assert not win.preview_bar.isVisible()
    assert "ışık" in pymupdf.open(tmp_path / "K.pdf")[0].get_text()


def test_ui_security_and_permissions(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 2)])
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda s, t, st, f, sel, o: (str(tmp_path / "S"), sel))

    def fill(dialog):
        dialog.first.setText("bir")
        dialog.second.setText("iki")
        assert not dialog.encrypt_button.isEnabled()
        dialog.second.setText("bir")
        dialog.allow["allow_modify"].setChecked(False)
        dialog.allow["allow_print"].setChecked(False)
        assert dialog.encrypt_button.isEnabled() and "kaldırılamaz" in dialog.warning.text()
        dialog.owner.setText("bir")
        assert not dialog.encrypt_button.isEnabled()
        dialog.owner.setText("yon")
        dialog.encrypt_button.click()
        return dialog.result()
    monkeypatch.setattr(mw.SecurityDialog, "exec", fill)
    win._security()
    assert win.view.document.base.encrypted and win.preview_bar.isVisible()
    win.preview_bar.save_as.click()
    win._close_current()
    monkeypatch.setattr(mw, "ask_password", lambda *a: "bir")
    win.open_paths([str(tmp_path / "S.pdf")])
    monkeypatch.setattr(mw, "ask_password", lambda *a: None)
    win.set_mode("edit")
    assert win.view.mode == "read" and win.mode_buttons["read"].isChecked()
    answers = ["yanlış", "yon"]
    monkeypatch.setattr(mw, "ask_password", lambda *a: answers.pop(0))
    win.set_mode("edit")
    assert win.view.mode == "edit" and not answers


def test_compress_dialog_never_freezes(win, tmp_path):  # noqa: F811
    import time

    import numpy
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from ui.compress_panel import CompressPanel
    rng = numpy.random.default_rng(1)
    d = pymupdf.open()
    for _ in range(4):
        small = rng.integers(90, 250, (320, 225, 3), dtype=numpy.uint8)
        b = io.BytesIO()
        Image.fromarray(numpy.kron(small, numpy.ones((10, 10, 1), numpy.uint8))).save(b, "JPEG", quality=95)
        d.new_page().insert_image((0, 0, 595, 842), stream=b.getvalue())
    d.save(tmp_path / "b.pdf")
    win.open_paths([str(tmp_path / "b.pdf")])
    dialog = CompressPanel(win, win.view.document, 0)
    dialog.show()
    last, worst = [time.time()], [0.0]

    def tick():
        now = time.time()
        worst[0], last[0] = max(worst[0], now - last[0]), now
    timer = QTimer(interval=10)
    timer.timeout.connect(tick)
    timer.start()
    wait(500)
    for key, level in ((Qt.Key.Key_Left, 49), (Qt.Key.Key_PageDown, 39)):  # hesap sürerken oynat
        QTest.keyClick(dialog.slider, key)
        assert dialog.slider.value() == level
        wait(150)
    for _ in range(300):
        if (39, 0) in dialog.images and 39 in dialog.results:
            break
        wait(100)
    timer.stop()
    assert dialog.facts[39]["changed"] == 4 and "tasarruf" in dialog.sizes.text() and "≈" not in dialog.sizes.text()
    QTest.mouseClick(dialog.cards[0], L)  # hazır profile basınca da seçilir
    assert dialog.slider.value() == 20 and dialog.cards[0].property("chosen")
    assert 20 in dialog.guesses  # hesaplanmadan tahmini hazır
    dialog.slider.setValue(39)
    assert not dialog.right.stale and dialog.go.isEnabled()
    dialog.next.click()
    for _ in range(100):
        if (39, 1) in dialog.images and (None, 1) in dialog.images:
            break
        wait(50)
    assert dialog.right.image and not dialog.right.stale
    dialog.reject()
    assert worst[0] < 0.7, worst


def test_compress_trims_fonts_and_shadows(tmp_path):
    from PIL import ImageFilter
    from core.shrink import contents, shrink
    font = str(ee.font_file(ee.font_families()[0], False, False))
    d = pymupdf.open()
    shadow = Image.effect_noise((1200, 300), 60).filter(ImageFilter.GaussianBlur(3))
    im = Image.new("RGB", shadow.size, (20, 20, 20))
    im.putalpha(shadow)
    b = io.BytesIO()
    im.save(b, "PNG")
    p = d.new_page()
    p.insert_image((50, 50, 550, 175), stream=b.getvalue())
    p.insert_text((50, 300), "Diriliş şğıöçü", fontname="F0", fontfile=font, fontsize=20)
    data = d.tobytes(deflate=True)
    out, changed = shrink(data, "", 100, 40, False)
    before, after = contents(data), contents(out)
    assert changed and after["fonts"] < before["fonts"] / 2 and after["images"] < before["images"] / 8
    assert pymupdf.open(stream=out)[0].get_text() == d[0].get_text()
