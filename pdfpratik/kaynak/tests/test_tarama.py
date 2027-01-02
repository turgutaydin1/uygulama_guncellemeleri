"""Boş sayfa, çoğaltma, bağlantı, yapıştırma, kaldığı sayfa ve tarayıcı penceresi."""
import io
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import blank, scan_clean as sc, scanner, settings  # noqa: E402
from core.pdf_document import pdf_bytes  # noqa: E402
from tests.test_ui import CTRL, L, NONE, app, make, order, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402


def until(ready, ms=15000):
    for _ in range(ms // 30):
        if ready():
            return True
        wait(30)
    return False


# ---------------------------------------------------------------- boş sayfa ve çoğaltma

def test_new_blank_pdf(win, tmp_path, monkeypatch):  # noqa: F811
    def fill(d):
        d.show()
        d.wide.click()
        d.styles["lines"].click()
        d.count.setValue(3)
        d.go.click()
        return d.result()
    monkeypatch.setattr(mw.BlankDialog, "exec", fill)
    win._home_function("blank")
    doc = win.view.document
    assert doc.title == "Yeni Belge.pdf" and doc.dirty and win.view.mode == "annotate"
    assert [p.size for p in doc.pages] == [(842, 595)] * 3 and doc.pages[0].source.doc[0].get_drawings()
    win._new_blank()
    assert win.view.document.title == "Yeni Belge 2.pdf"
    plain, squares = blank.make((595, 842)), blank.make((595, 842), 1, "squares")
    assert not plain.doc[0].get_drawings() and squares.doc[0].get_drawings()


def test_blank_page_between_and_duplicate(win, tmp_path, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 3)], "edit")
    doc, desk = win.view.document, win.view.desk
    desk.canvas.set_selection([doc.pages[0].uid])
    monkeypatch.setattr(mw.BlankDialog, "exec", lambda d: d.go.click() or d.result())
    desk.blank_button.click()
    assert len(doc.pages) == 4 and doc.pages[1].source is not doc.base and doc.pages[1].size == doc.pages[0].size
    win._undo()
    # çoğaltılan sayfa bağımsızdır
    desk.canvas.set_selection([doc.pages[0].uid, doc.pages[2].uid])
    desk.bar.duplicate.emit()
    assert order(doc) == ["A1", "A1", "A2", "A3", "A3"] and len(desk.canvas.selected) == 2
    from core.editor_engine import TextEdit
    doc.set_edits(doc.pages[1].uid, [TextEdit(100, 200, "YALNIZ KOPYA")])
    doc.rotate([doc.pages[4].uid])
    out = pymupdf.open(stream=pdf_bytes(doc.pages, doc.base))
    texts = [p.get_text() for p in out]
    assert ["YALNIZ" in t for t in texts] == [False, True, False, False, False]
    assert [p.rotation for p in out] == [0, 0, 0, 0, 90] and texts[3].split()[0] == texts[4].split()[0] == "A3"


def test_filling_a_blank_page(win, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mw.BlankDialog, "exec", lambda d: d.go.click() or d.result())
    win._new_blank()
    wait(60)
    reader, doc = win.view.reader, win.view.document
    c, bar = reader.canvas, reader.starter
    assert bar.isVisible() and reader.rect().contains(bar.geometry()) and c.y() >= bar.height()
    assert all(b.width() >= b.sizeHint().width() for b in bar.buttons.values())
    bar.buttons["write"].click()  # sayfanın başından yaz, kenara gelince alt satıra geç
    QTest.keyClicks(c.editor, "uzun bir cumle " * 12)
    c.flush()
    first = doc.pages[0].edits[0]
    assert first.width == 595 - 114 and len(first.layout()[0]) > 1 and first.y == 57
    bar.buttons["write"].click()
    assert c.editor.edit.y > 57 + 20  # ikincisi altından devam eder
    c.cancel_editor()
    Image.new("RGB", (60, 40), "red").save(tmp_path / "r.png")
    from ui import reader_view as rv
    monkeypatch.setattr(rv.QFileDialog, "getOpenFileName", lambda *a, **k: (str(tmp_path / "r.png"), ""))
    bar.buttons["image"].click()
    assert len(doc.pages[0].edits) == 2
    bar.buttons["sign"].click()
    assert reader.drawer.isVisible()
    reader.show_drawer(False)
    # uzun yazı yapıştırma: sığmazsa sorar, sayfalara böler
    asked = []
    monkeypatch.setattr(mw, "ask", lambda *a, **k: asked.append(a[1]) or True)
    words = [f"kelime{i}" for i in range(2500)]
    QApplication.clipboard().setText(" ".join(words))
    bar.buttons["paste"].click()
    assert "sığmıyor" in asked[0] and len(doc.pages) > 2
    out = pymupdf.open(stream=pdf_bytes(doc.pages, doc.base))
    seen = " ".join(p.get_text() for p in out).split()
    assert [w for w in seen if w.startswith("kelime")] == words  # hiçbir kelime kaybolmaz
    # klasörden bırakılan resim
    count = sum(len(p.edits) for p in doc.pages)
    monkeypatch.setattr(mw, "ask", lambda *a, **k: "page")
    win._dropped([str(tmp_path / "r.png")])
    assert sum(len(p.edits) for p in doc.pages) == count + 1 and len(win.views) == 1
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileNames", lambda *a, **k: ([make(tmp_path / "A.pdf", 2)], ""))
    n = len(doc.pages)
    bar.buttons["file"].click()
    assert len(doc.pages) == n + 2
    wait(50)
    assert not bar.isVisible()  # dolu sayfaya bakarken görünmez


# ---------------------------------------------------------------- bağlantı, yapıştırma, kaldığı sayfa

@pytest.mark.parametrize("turn", [0, 90])
def test_links_work(win, tmp_path, monkeypatch, turn):  # noqa: F811
    d = pymupdf.open(make(tmp_path / "A.pdf", 5))
    d[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(50, 45, 150, 70), "page": 3, "to": pymupdf.Point(0, 0)})
    d[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 200, 150, 230), "uri": "https://ornek.com/a"})
    d[0].insert_link({"kind": pymupdf.LINK_LAUNCH, "from": pymupdf.Rect(50, 300, 150, 330), "file": "zararli.exe"})
    d[0].set_rotation(turn)
    d.save(tmp_path / "B.pdf")
    win.open_paths([str(tmp_path / "B.pdf")])
    wait(80)
    c, doc = win.view.reader.canvas, win.view.document
    spin = pymupdf.open(tmp_path / "B.pdf")[0].rotation_matrix

    def click(x, y):
        q = pymupdf.Point(x, y) * spin
        QTest.mouseClick(c.viewport(), L, NONE, c.mapper(doc.pages[0].uid).to_screen(QPointF(q.x, q.y)).toPoint())
        wait(30)
    asked, opened = [], []
    monkeypatch.setattr(mw, "ask", lambda *a, **k: asked.append(a[1]) or True)
    monkeypatch.setattr(mw.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    click(100, 215)
    assert "ornek.com" in asked[0] and opened == ["https://ornek.com/a"]  # internet adresi sorulmadan açılmaz
    click(100, 315)
    assert len(asked) == 1 and len(opened) == 1  # program çalıştıran bağlantı yok sayılır
    doc.move([doc.pages[3].uid], 5)  # hedef sayfa taşınsa da bulunur
    click(100, 57)
    assert c.current_page() == 4


def test_paste_picture(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 1)])
    wait(50)
    clip, c = QApplication.clipboard(), win.view.reader.canvas
    clip.setText("yazı")
    QTest.keyClick(c, Qt.Key.Key_V, CTRL)
    assert win.view.document.pages[0].edits[0].text == "yazı"
    win._undo()
    assert not win.view.document.dirty
    image = QImage(80, 40, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    clip.setImage(image)
    QTest.keyClick(c, Qt.Key.Key_V, CTRL)
    assert win.view.mode == "annotate" and len(win.view.document.pages[0].edits) == 1
    Image.new("RGB", (30, 60), "blue").save(tmp_path / "r.png")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "r.png"))])
    clip.setMimeData(mime)
    QTest.keyClick(c, Qt.Key.Key_V, CTRL)
    assert len(win.view.document.pages[0].edits) == 2 and win.view.document.pages[0].edits[1].height > 100


def test_opens_where_you_left(win, tmp_path):  # noqa: F811
    path = make(tmp_path / "A.pdf", 9)
    win.open_paths([path])
    wait(50)
    win.view.reader.canvas.go_to(6)
    assert win.close_view(win.view)
    win.open_paths([path])
    wait(80)
    assert win.view.reader.canvas.current_page() == 6 and "sayfa 7" in win.toast.text()
    win.close_view(win.view)
    settings.set_resume(False)
    win.open_paths([path])
    wait(80)
    assert win.view.reader.canvas.current_page() == 0
    settings.clear_recent()
    assert settings.last_page(path) == 0


# ---------------------------------------------------------------- görüntü düzeltme

@pytest.fixture(scope="module")
def paper():
    d = pymupdf.open()
    p = d.new_page()
    for i in range(28):
        p.insert_text((60, 90 + i * 22), f"Satir {i + 1}: Kulubumuz bu yil on ikinci yasini kutluyor.", fontsize=11)
    p.draw_circle((450, 760), 30, color=(0.1, 0.2, 0.8), width=3)
    pm = p.get_pixmap(dpi=150)
    return np.frombuffer(pm.samples, np.uint8).reshape(pm.h, pm.w, 3).copy()


def tilted(image, angle):
    h, w = image.shape[:2]
    return cv2.warpAffine(image, cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1), (w, h), borderValue=(240,) * 3)


def photo_of(image):
    """Kahverengi masada, eğik ve gölgeli çekilmiş kâğıt."""
    h, w = image.shape[:2]
    quad = np.float32([(700, 160), (1720, 230), (1800, 1760), (560, 1690)])
    m = cv2.getPerspectiveTransform(np.float32([(0, 0), (w, 0), (w, h), (0, h)]), quad)
    out = np.full((1900, 2500, 3), (110, 80, 55), np.uint8)
    out = np.clip(out + np.random.default_rng(1).normal(0, 10, out.shape), 0, 255).astype(np.uint8)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), m, (2500, 1900))
    out = np.where(mask[..., None] > 0, cv2.warpPerspective(image, m, (2500, 1900)), out)
    return (out * np.linspace(1, 0.6, 2500)[None, :, None]).astype(np.uint8), quad


@pytest.mark.parametrize("angle", [0, 0.6, -2.4, 7])
def test_straighten(paper, angle):
    assert abs(sc.skew(tilted(paper, angle)) + angle) < 0.25
    assert abs(sc.skew(sc.straighten(tilted(paper, angle)))) < 0.25


def test_trim_blank_and_whiten(paper):
    edged = cv2.copyMakeBorder(paper, 25, 0, 30, 0, cv2.BORDER_CONSTANT, value=(20, 20, 20))
    cut = sc.trim(edged)
    assert abs(cut.shape[0] - paper.shape[0]) < 12 and abs(cut.shape[1] - paper.shape[1]) < 12
    assert sc.trim(paper).shape == paper.shape  # temiz sayfaya dokunmaz
    noisy = np.clip(np.full(paper.shape, 238.0) + np.random.default_rng(2).normal(0, 5, paper.shape), 0, 255).astype(np.uint8)
    cv2.circle(noisy, (25, 600), 14, (50, 50, 50), -1)  # delgeç deliği
    assert sc.is_blank(noisy) and not sc.is_blank(paper)
    cv2.putText(noisy, "Sayfa 3", (500, 900), 0, 1, (30, 30, 30), 2)
    assert not sc.is_blank(noisy)
    yellow = (paper * np.linspace(1, 0.65, paper.shape[1])[None, :, None] * np.array([1, 0.97, 0.85])).astype(np.uint8)
    white = sc.whiten(yellow)
    assert np.median(white) == 255 and np.percentile(white, 20) > 245
    x, y = round(450 / 72 * 150), round(730 / 72 * 150)  # mavi mühür mavi kalır
    r, g, b = white[y - 6:y + 6, x - 6:x + 6].reshape(-1, 3).min(axis=0)
    assert b > r + 60
    band = yellow.copy()  # renkli şerit ve fotoğraf olduğu gibi kalır
    band[1000:1200] = (np.array([8, 145, 178]) * np.linspace(1, 0.8, band.shape[1])[:, None]).astype(np.uint8)
    out = sc.whiten(band)
    assert np.abs(out[1100, 200].astype(int) - (8, 145, 178)).max() < 60 and np.median(out[600]) == 255


def test_photo_becomes_a_page(paper):
    photo, quad = photo_of(paper)
    corners = sc.find_corners(photo)
    assert corners and all(abs(x * 2500 - qx) < 25 and abs(y * 1900 - qy) < 25 for (x, y), (qx, qy) in zip(corners, quad))
    page = sc.clean(photo, sc.Fixes(), corners)
    assert page.shape[0] > page.shape[1] and np.median(page) == 255 and abs(sc.skew(page)) < 0.3
    assert sc.find_corners(paper) is None  # kâğıt zaten bütün resim


def test_two_sided_order():
    assert sc.interleave("ABC", "321") == list("A1B2C3") and sc.interleave("ABC", "123", False) == list("A1B2C3")
    assert sc.interleave("ABC", "2") == list("A2BC")


# ---------------------------------------------------------------- pencere

def png(image) -> bytes:
    out = io.BytesIO()
    Image.fromarray(image).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def device(monkeypatch):
    """Sahte tarayıcı: sıradaki kâğıtları verir."""
    state = {"stacks": [], "orders": []}
    monkeypatch.setattr(scanner, "devices", lambda: [scanner.Device("a", "Birinci"), scanner.Device("b", "İkinci")])

    def scan(order, page_done=None, stopped=lambda: False):
        state["orders"].append(order)
        return state["stacks"].pop(0)
    monkeypatch.setattr(scanner, "scan", scan)
    return state


def number_page(n):
    image = np.full((1170, 827, 3), 245, np.uint8)
    cv2.putText(image, f"SAYFA {n}", (150, 500), 0, 4, (20, 20, 20), 9)
    return png(image)


def names(d):
    return [d.pages[d.list.item(i).data(Qt.ItemDataRole.UserRole)].raw for i in range(d.list.count())]


def test_scan_two_passes_reorder_and_remember(win, device, monkeypatch):  # noqa: F811
    from ui import scan_dialog as sd
    p = {n: number_page(n) for n in range(1, 7)}
    device["stacks"] = [[p[1], p[3], p[5]], [p[6], p[4], p[2]], [p[1]]]
    d = sd.ScanDialog(win)
    d.show()
    d.device.setCurrentIndex(1)
    d.source.setCurrentIndex(d.source.findData("two-pass"))
    d.quality.setCurrentIndex(0)
    monkeypatch.setattr(sd, "ask", lambda *a, **k: True)
    d.scan_button.click()
    assert names(d) == [p[n] for n in range(1, 7)] and "6 sayfa" in d.count.text() and d.flip.isVisible()
    d.flip.click()
    assert names(d) == [p[n] for n in (1, 6, 3, 4, 5, 2)]
    d.flip.click()
    # sürükleyerek sıralama: 5 ve 6 en başa
    d.list.clearSelection()
    for i in (4, 5):
        d.list.item(i).setSelected(True)
    d.list.move_to(0)
    assert names(d) == [p[n] for n in (5, 6, 1, 2, 3, 4)] and d.list.item(0).text() == "Sayfa 1"
    # tek sayfayı yeniden tara, döndür, sil
    d.list.clearSelection()
    d.list.item(1).setSelected(True)
    d.again.click()
    assert names(d)[1] == p[1] and not device["orders"][-1].feeder
    size = d._page(1).size
    d.turn.click()
    assert d._page(1).size == size[::-1]
    d.remove.click()
    assert d.list.count() == 5
    d.list.clear()
    d.reject()
    again = sd.ScanDialog(win)  # ayarlar hatırlanır
    assert again.device.currentData() == "b" and again.source.currentData() == "two-pass" and again.quality.currentData() == 150
    again.reject()


def test_blank_pages_are_left_out(win, device):  # noqa: F811
    from ui.scan_dialog import ScanDialog
    device["stacks"] = [[number_page(1), png(np.full((1170, 827, 3), 244, np.uint8)), number_page(2)]]
    d = ScanDialog(win)
    d.show()
    d.source.setCurrentIndex(1)
    d.scan_button.click()
    assert "2 sayfa alınacak, 1 sayfa alınmayacak" == d.count.text() and "Boş" in d.list.item(1).text()
    d.list.item(1).setCheckState(Qt.CheckState.Checked)  # istersen geri alınır
    assert "3 sayfa" in d.count.text() and d.list.item(2).text() == "Sayfa 3"
    d.fixes["blank"].click()
    d.fixes["blank"].click()
    assert "2 sayfa" in d.count.text()
    d.list.clear()
    d.reject()


def test_scan_goes_into_open_document(win, tmp_path, device, monkeypatch):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 3)])
    device["stacks"] = [[number_page(1)]]

    def run(d):
        d.show()
        d.scan_button.click()
        d.into.click()
        assert d.where.isVisible() and "Belgeye Ekle" in d.go.text()
        d.where.setCurrentIndex(1)
        d.read.setChecked(False)
        d.go.click()
        return d.result()
    monkeypatch.setattr(mw.ScanDialog, "exec", run)
    win._scan()
    doc = win.view.document
    assert len(win.views) == 1 and len(doc.pages) == 4 and doc.pages[1].source.name == "Taranan.pdf" and doc.can_undo
    w, h = doc.pages[1].size
    assert abs(w - 827 / 200 * 72) < 12 and h > w


def test_phone_photo_in_the_window(win, tmp_path, monkeypatch, paper):  # noqa: F811
    from ui import scan_dialog as sd
    photo, _ = photo_of(paper)
    Image.fromarray(photo).save(tmp_path / "foto.jpg", quality=92)
    (tmp_path / "not.heic").write_bytes(b"x")
    monkeypatch.setattr(scanner, "devices", lambda: [])
    d = sd.ScanDialog(win)
    d.show()
    assert not d.scan_button.isEnabled() and d.photo_button.isEnabled() and d.empty.isVisible()
    d.add_photos([str(tmp_path / "foto.jpg"), str(tmp_path / "not.heic")])
    assert d.list.count() == 1 and "HEIC" in d.note.text() and d._page(0).corners
    before = d._page(0).size

    def whole(c):
        c.show()
        c.board.corners[0] = (0.9, 0.9)
        c.go.click()
        assert c.note.text() and c.isVisible()  # karışmış köşeler kabul edilmez
        c._put(sd.CornerDialog.__init__.__globals__["FULL"])
        c.go.click()
        return c.result()
    monkeypatch.setattr(sd.CornerDialog, "exec", whole)
    d.list.item(0).setSelected(True)
    d.edges.click()
    assert d._page(0).corners is None and d._page(0).size != before
    d.enlarge.click()
    assert until(lambda: not d.look.sheet.image.isNull())
    d.look.back.click()
    d.go.click()
    doc = pymupdf.open(stream=d.data)
    w, h = doc[0].rect.width, doc[0].rect.height
    assert doc.page_count == 1 and 590 < max(w, h) < 850  # fotoğraf A4'e sığar
