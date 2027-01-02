"""Arka plan: boş belgede, açık belgede ve sayfaya eklenen resimden."""
import io

import numpy as np
import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from core import backdrop, blank, ocr, replacer, stamp
from core.backdrop import Backdrop
from core.pdf_document import PdfDocument, Source, pdf_bytes
from tests.test_faz3 import app, make, wait, win  # noqa: F401
from ui import main_window as mw

PINK = (1.0, 0.8, 0.9)


def picture(size=(900, 300), color=(40, 120, 200)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def corner(data: bytes, n=0):
    page = pymupdf.open(stream=data)[n]
    pix = page.get_pixmap(dpi=50)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
    return [tuple(int(v) for v in a[y, x]) for y, x in ((3, 3), (3, -4), (-4, 3), (-4, -4))]


def near(a, b):
    return all(abs(x - y) <= 6 for x, y in zip(a, b))


def scan_page(path):
    d = pymupdf.open()
    d.new_page().insert_image((0, 0, 595, 842), stream=picture((595, 842), (250, 250, 250)))
    d.save(path)
    return str(path)


def test_blank_document_with_color_and_picture():
    color = blank.make((595, 842), 2, "lines", back=Backdrop(color=PINK))
    assert all(near(c, (255, 204, 230)) for n in (0, 1) for c in corner(color.data, n))
    image = blank.make((842, 595), 3, back=Backdrop(image=picture()))
    assert all(near(c, (40, 120, 200)) for c in corner(image.data, 2))
    assert len({i[0] for n in range(3) for i in image.doc[n].get_images()}) == 1  # resim bir kez gömülür
    assert not ocr.looks_scanned(image.refs())  # taranmış belge sanılmaz


def test_cover_keeps_shape_and_fades():
    half = Image.new("RGB", (1000, 500), "white")
    half.paste((0, 0, 0), (250, 0, 750, 500))  # ortadaki kare siyah
    out = io.BytesIO()
    half.save(out, "PNG")
    square = Image.open(io.BytesIO(backdrop.cover(out.getvalue(), 500, 500)))
    assert square.size == (500, 500) and np.asarray(square).max() < 20  # yanlardan kırpıldı, ezilmedi
    assert abs(int(np.asarray(Image.open(io.BytesIO(backdrop.cover(out.getvalue(), 500, 500, 40)))).mean()) - 153) < 4


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_open_document(tmp_path, rotation):
    path = make(tmp_path / "A.pdf", 3)
    doc = PdfDocument(Source(open(path, "rb").read(), "A.pdf"))
    doc.rotate([p.uid for p in doc.pages]) if rotation else None
    for _ in range(rotation // 90 - 1):
        doc.rotate([p.uid for p in doc.pages])
    before = [p.get_text() for p in pymupdf.open(stream=pdf_bytes(doc.pages, doc.base))]
    for back, color in ((Backdrop(color=PINK), (255, 204, 230)), (Backdrop(image=picture()), (40, 120, 200))):
        data = stamp.apply(doc.pages, doc.base, stamp.Stamp(back=back, pages=frozenset({0, 2})), "A")
        out = pymupdf.open(stream=data)
        assert [p.get_text() for p in out] == before
        assert all(near(c, color) for n in (0, 2) for c in corner(data, n)) and corner(data, 1)[0] == (255, 255, 255)
        refs = Source(data, "B").refs()
        assert not ocr.is_scanned(refs[0]) and not replacer.is_scan(refs[0]) and replacer.find(refs, "A1")


def test_full_page_is_told(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([scan_page(tmp_path / "T.pdf")])
    told = []
    monkeypatch.setattr(mw, "show_error", lambda parent, text: told.append(text))

    def run(d):
        d.back_on.setChecked(True)
        assert not d.mark.isChecked() and d.go.isEnabled()
        for _ in range(200):
            if d.note.text():
                break
            wait(30)
        assert "zemini dolu" in d.note.text()
        d.back.picture.setChecked(True)
        assert not d.go.isEnabled()  # resim seçilmeden eklenmez
        d.back.plain.setChecked(True)
        d._finish()
        d.done(1)
        return 1
    monkeypatch.setattr(mw.StampDialog, "exec", run)
    count = len(win.views)
    win._stamp()
    assert told and "zemini dolu" in told[0] and len(win.views) == count


def test_picture_becomes_backdrop(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 3)], "annotate")
    view = win.view
    c, doc, bar = view.reader.canvas, view.document, view.reader.object_bar
    c.place_image(picture(), large=True)
    wait(60)
    assert bar.back.isVisible()
    bar.back.click()
    wait(80)
    edit = doc.pages[0].edits[0]
    assert edit.behind and len(doc.pages[0].edits) == 1 and not bar.back.isVisible() and bar.remove.isVisible()
    assert not bar.grip.isVisible() and not c._handles()
    data = pdf_bytes(doc.pages, doc.base)
    assert all(near(x, (40, 120, 200)) for x in corner(data)) and "A1" in pymupdf.open(stream=data)[0].get_text()
    assert bar.fade.isVisible() and bar.strength.value() == 100
    bar.strength.setValue(50)
    assert all(near(x, (147, 187, 227)) for x in corner(pdf_bytes(doc.pages, doc.base))) and bar.fade.isVisible()
    bar.strength.setValue(100)  # soldurulan resim eski canlılığına döner
    assert all(near(x, (40, 120, 200)) for x in corner(pdf_bytes(doc.pages, doc.base)))
    win._undo()
    win._undo()
    monkeypatch.setattr(mw.SpreadDialog, "exec", lambda d: 1)
    bar.spread.click()
    assert [len(p.edits) for p in doc.pages] == [1, 1, 1] and all(p.edits[0].behind for p in doc.pages)
    win._undo()
    assert [len(p.edits) for p in doc.pages] == [1, 0, 0]
    c.clear_selection()
    rect = c._page_rect(0)
    QTest.mouseClick(c.viewport(), Qt.MouseButton.LeftButton, pos=QPointF(rect.right() - 30, rect.bottom() - 40).toPoint())
    assert c.picked_edit() is doc.pages[0].edits[0]
    c.delete_selected()
    assert not doc.pages[0].edits
