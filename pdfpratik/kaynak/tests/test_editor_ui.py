"""Düzenle & İşaretle araçları, gerçek fare ve klavye olaylarıyla."""
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import editor_engine as ee  # noqa: E402
from core.pdf_document import pdf_bytes  # noqa: E402
from tests.test_ui import CTRL, L, NONE, app, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402
from ui import reader_view as rv  # noqa: E402


@pytest.fixture(params=[0, 90], ids=["düz", "döndürülmüş"])
def ed(win, tmp_path, request):  # noqa: F811
    d = pymupdf.open()
    for n in range(3):
        p = d.new_page(width=500, height=500)
        for i in range(5):
            p.insert_text((60, 100 + i * 14), f"satir{i} ortak kelime {n}", fontsize=11, rotate=0)
    if request.param:  # yazının ekranda düz durduğu ama dosyada /Rotate taşıyan sayfa
        turned = pymupdf.open()
        for n in range(3):
            p = turned.new_page(width=500, height=500)
            p.show_pdf_page(p.rect, d, n, rotate=request.param)
            p.set_rotation(request.param)
        d = turned
    d.save(tmp_path / "A.pdf")
    win.open_paths([str(tmp_path / "A.pdf")], "annotate")
    wait(80)
    c = win.view.reader.canvas
    assert c.editing and win.view.reader.toolbar.isVisible()
    return Tester(win, c, tmp_path)


class Tester:
    def __init__(self, win, c, tmp):  # noqa: F811
        self.win, self.c, self.tmp, self.doc = win, c, tmp, win.view.document

    @property
    def ref(self):
        return self.doc.pages[0]

    def tool(self, name):
        QTest.mouseClick(self.win.view.reader.toolbar.buttons[name], L)

    def pos(self, x, y):
        return self.c.mapper(self.ref.uid).to_screen(QPointF(x, y))

    def send(self, kind, pos, buttons):
        vp = self.c.viewport()
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else L
        QApplication.sendEvent(vp, QMouseEvent(kind, pos, vp.mapToGlobal(pos), button, buttons, NONE))

    def drag(self, a, b, steps=6):
        a, b = self.pos(*a), self.pos(*b)
        self.send(QEvent.Type.MouseButtonPress, a, L)
        for k in range(1, steps + 1):
            self.send(QEvent.Type.MouseMove, a + (b - a) * k / steps, L)
        self.send(QEvent.Type.MouseButtonRelease, b, Qt.MouseButton.NoButton)

    def click(self, x, y):
        self.drag((x, y), (x, y), 0)

    def text(self):
        return self.ref.view[0].doc[self.ref.view[1]].get_text()


def test_markup_tools_and_selection(ed):
    for tool in ("highlight", "underline", "strikeout", "squiggly"):
        ed.tool(tool)
        ed.drag((62, 97), (110, 97))
    assert [e.kind for e in ed.ref.edits] == ["highlight", "underline", "strikeout", "squiggly"]
    # önce seç, sonra tek tıkla uygula
    ed.tool("select")
    ed.drag((62, 139), (120, 153))
    assert "satir3" in ed.c.text_of(ed.ref.uid).text(*ed.c.text_range[1:])
    QTest.keyClick(ed.c, Qt.Key.Key_C, CTRL)
    assert "satir3" in QApplication.clipboard().text()
    bar = ed.win.view.reader.selection_bar
    assert bar.isVisible() and ed.win.view.reader.rect().contains(bar.geometry())
    QApplication.clipboard().clear()
    bar.copy.click()
    assert "satir3" in QApplication.clipboard().text() and "Ctrl+V" in ed.win.toast.text()
    ed.tool("highlight")
    assert not bar.isVisible()
    assert len(ed.ref.edits) == 5 and len(ed.ref.edits[4].quads) == 2 and ed.c.tool == "select"
    # seçili işaretin rengini değiştir, sonra sil
    ed.click(70, 97)
    bar = ed.win.view.reader.toolbar
    assert ed.c.picked_edit().kind == "squiggly"
    bar.controls.colors.buttons[3].click()
    assert rv.to_hex(ed.c.picked_edit().color) == rv.COLORS[3].lower()
    QTest.keyClick(ed.c, Qt.Key.Key_Delete)
    assert len(ed.ref.edits) == 4


def test_delete_and_erase(ed):
    ed.tool("deltext")
    ed.click(70, 111)  # tek tık: kelime
    assert "satir1" not in ed.text() and "satir0" in ed.text() and ed.text().count("ortak") == 5
    ed.tool("erase")
    ed.drag((55, 130), (300, 162))
    assert "satir3" not in ed.text() and "satir4" not in ed.text() and "satir2" in ed.text()
    QTest.keyClick(ed.c, Qt.Key.Key_Z, CTRL)
    QTest.keyClick(ed.c, Qt.Key.Key_Z, CTRL)
    assert "satir1" in ed.text() and "satir4" in ed.text() and not ed.doc.dirty
    QTest.keyClick(ed.c, Qt.Key.Key_Y, CTRL)
    assert "satir1" not in ed.text()


def test_type_edit_move_resize_text(ed):
    ed.tool("text")
    ed.click(100, 300)
    QTest.keyClicks(ed.c.editor, "deneme")
    bar = ed.win.view.reader.toolbar
    bar.controls.bold.click()
    ed.c.editor.insertPlainText(" ğüşıİöç")
    ed.click(400, 450)  # dışına tıklamak bitirir, yeni kutu açmaz
    assert ed.c.editor is None
    e = ed.ref.edits[0]
    assert e.text == "deneme ğüşıİöç" and e.bold and "ğüşıİöç" in ed.text()
    box = ee.bounds(e)
    assert abs(box.left() - 100) < 2 and box.top() < 300 < box.bottom()
    ed.tool("select")
    middle = box.center()
    ed.drag((middle.x(), middle.y()), (middle.x() + 50, middle.y() + 30))
    assert ed.ref.edits[0].x == pytest.approx(e.x + 50, abs=1) and ed.ref.edits[0].y == pytest.approx(e.y + 30, abs=1)
    right = ee.bounds(ed.ref.edits[0])
    ed.drag((right.right() + 3, right.center().y()), (right.left() + 60, right.center().y()))
    assert ed.ref.edits[0].width == pytest.approx(57, abs=4)
    assert len(ed.ref.edits[0].layout()[0]) == 2
    b = ee.bounds(ed.ref.edits[0])
    QTest.mouseDClick(ed.c.viewport(), L, NONE, ed.pos(b.center().x(), b.top() + 6).toPoint())
    assert ed.c.editor is not None
    QTest.keyClick(ed.c.editor, Qt.Key.Key_Escape)
    assert ed.c.editor is None and ed.ref.edits[0].text == "deneme ğüşıİöç"


def test_replace_text_in_place(ed):
    def word(page):
        r = pymupdf.Rect(next(w for w in page.get_text("words") if w[4] == "satir2")[:4]) * page.rotation_matrix
        return tuple(r.normalize())
    before = word(ed.ref.view[0].doc[0])
    ed.tool("replace")
    ed.click(70, 125)
    assert ed.c.editor.toPlainText() == "satir2 ortak kelime 0"
    ed.c.flush()
    assert not ed.ref.edits  # değişmediyse dokunma
    ed.click(70, 125)
    ed.c.editor.setPlainText("satir2 değişti")
    ed.win.save()
    assert ed.win.saved and not ed.doc.dirty
    page = pymupdf.open(ed.tmp / "A.pdf")[0]
    text = page.get_text()
    assert "satir2 değişti" in text and text.count("ortak") == 4 and "satir1" in text and "satir3" in text
    after = word(page)
    assert abs(after[0] - before[0]) < 1 and abs(after[3] - before[3]) < 2


@pytest.mark.parametrize("kind", ["rect", "ellipse", "line", "arrow"])
def test_shapes_draw_move_resize_delete(ed, kind):
    ed.tool(kind)
    ed.drag((200, 250), (300, 320))
    e = ed.ref.edits[0]
    assert e.kind == kind and ee.bounds(e).getCoords() == pytest.approx((200, 250, 300, 320), abs=1.5)
    assert ed.c.tool == "select" and ed.c.picked_edit() is e
    bar = ed.win.view.reader.toolbar
    assert bar.controls.fill.isVisibleTo(bar.controls) == (kind in ("rect", "ellipse"))
    bar.controls.width_choice.menu().actions()[4].trigger()
    assert ed.c.picked_edit().width == 5
    at = (250, 285) if kind in ("line", "arrow") else (250, 250)
    ed.drag(at, (at[0] + 20, at[1] + 40))
    assert ee.bounds(ed.ref.edits[0]).getCoords() == pytest.approx((220, 290, 320, 360), abs=2)
    ed.drag((323, 363) if kind not in ("line", "arrow") else (320, 360), (350, 400))
    assert ee.bounds(ed.ref.edits[0]).getCoords() == pytest.approx((220, 290, 350, 400), abs=6)
    QTest.keyClick(ed.c, Qt.Key.Key_Delete)
    assert not ed.ref.edits


def test_pen_and_fill(ed):
    ed.tool("ink")
    ed.drag((200, 200), (260, 240), 12)
    ed.drag((200, 260), (260, 300), 12)
    assert [e.kind for e in ed.ref.edits] == ["ink", "ink"] and len(ed.ref.edits[0].points) > 5
    ed.tool("rect")
    ed.win.view.reader.toolbar.controls.fill.menu().actions()[1].trigger()
    ed.drag((300, 200), (400, 300))
    assert ed.ref.edits[2].fill


def test_notes(ed):
    def answer(text, button):
        def act():
            d = QApplication.activeModalWidget()
            if text is not None:
                d.edit.setPlainText(text)
            next(b for b in d.findChildren(rv.Button) if b.text() == button).click()
        QTimer.singleShot(60, act)
    ed.tool("note")
    answer("ilk not ğş", "Tamam")
    ed.click(300, 100)
    assert ed.ref.edits[0].text == "ilk not ğş"
    note = ed.c.notes_on(ed.ref.uid)[0]
    at = (note.box.center().x(), note.box.center().y())
    ed.tool("select")
    ed.drag(at, (at[0] + 40, at[1] + 20))
    assert ed.ref.edits[0].x == pytest.approx(340, abs=1.5)
    answer("değişti", "Tamam")
    ed.click(at[0] + 40, at[1] + 20)
    assert ed.ref.edits[0].text == "değişti"
    answer(None, "Notu Sil")
    ed.click(at[0] + 40, at[1] + 20)
    assert not ed.ref.edits


def test_area_menu(ed, monkeypatch):
    ed.tool("area")
    ed.drag((50, 85), (250, 130))
    menu = ed.win.view.reader.area_menu
    assert menu.isVisible() and ed.win.view.reader.rect().contains(menu.geometry())
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName",
                        lambda self, t, start, f, sel, o: (str(ed.tmp / "alan"), sel))
    for action in menu.menus[1].actions()[1:]:
        action.trigger()
    import docx
    import openpyxl
    from PIL import Image
    body = docx.Document(ed.tmp / "alan.docx").element.xml
    assert "satir1" in body and "satir4" not in body
    cells = [str(c.value) for row in openpyxl.load_workbook(ed.tmp / "alan.xlsx").active for c in row]
    assert any("satir1" in c for c in cells) and not any("satir4" in c for c in cells)
    assert Image.open(ed.tmp / "alan.png").width == pytest.approx(200 / 72 * 300, abs=6)
    assert (ed.tmp / "alan.jpg").exists() and len(ed.win.saved) == 4
    menu.menus[2].actions()[0].trigger()
    assert QApplication.clipboard().image().width() > 700
    menu.menus[2].actions()[1].trigger()
    assert QApplication.clipboard().text().startswith("satir0")
    menu.menus[1].actions()[0].trigger()  # PDF: önce yeni sekme
    assert ed.win.tabs.count() == 2 and ed.win.view.document.dirty and "alan" in ed.win.view.document.title
    assert not (ed.tmp / "alan.pdf").exists() and len(ed.win.saved) == 4
    assert ed.win.save() and len(ed.win.saved) == 5
    pdf = pymupdf.open(ed.tmp / "alan.pdf")
    assert (pdf[0].rect.width, pdf[0].rect.height) == pytest.approx((200, 45), abs=1.5)
    assert "satir1" in pdf[0].get_text() and "satir4" not in pdf[0].get_text()


def test_cover_the_chosen_area(ed):
    """Alan seçince çıkan Karart, Beyazla Kapat ve Alan Sil hemen uygulanır, altındaki gerçekten silinir."""
    from tests.test_form_destek import pdf_bytes
    menu = ed.win.view.reader.area_menu
    for tool, dark in (("blackout", True), ("whiteout", False), ("erase", False)):
        ed.tool("area")
        ed.drag((50, 85), (250, 130))
        menu.covers[tool].click()
        assert not menu.isVisible() and ed.c.area is None and ed.doc.dirty
        page = pymupdf.open(stream=pdf_bytes(ed.doc.pages, ed.doc.base))[0]
        assert "satir1" not in page.get_text() and "satir4" in page.get_text()
        assert (page.get_pixmap().pixel(150, 100)[0] < 40) == dark
        QTest.keyClick(ed.c, Qt.Key.Key_Z, CTRL)  # tek adımda geri gelir
        assert not ed.doc.dirty


def test_crop_scopes(ed, monkeypatch):
    for k, scope in enumerate(("page", "all", "range")):
        monkeypatch.setattr(mw, "ask_range", lambda *a: [1])
        ed.tool("area")
        ed.drag((50, 85), (250, 235))
        ed.win.view.reader.area_menu.menus[0].actions()[k].trigger()
        small = [round(p.size[0]) < 300 for p in ed.doc.pages]
        assert small == [[True, False, False], [True] * 3, [False, True, False]][k]
        QTest.keyClick(ed.c, Qt.Key.Key_Z, CTRL)
        assert not ed.doc.dirty
    assert not ed.win.view.reader.area_menu.isVisible()


def test_edits_follow_rotation_and_desk(ed):
    ed.tool("rect")
    ed.drag((100, 200), (200, 260))
    ed.win.set_mode("edit")
    ed.doc.rotate([ed.ref.uid])
    ed.win.set_mode("annotate")
    wait(30)
    ed.tool("select")
    ed.c.picked = (ed.ref.uid, 0)
    m = ed.c.mapper(ed.ref.uid)
    r = m.to_screen(ee.bounds(ed.ref.edits[0]))
    assert r.height() > r.width()
    a = m.to_page(QPointF(r.center().x(), r.top()))
    b = m.to_page(QPointF(r.center().x() + 30, r.top()))
    ed.drag((a.x(), a.y()), (b.x(), b.y()))
    r2 = m.to_screen(ee.bounds(ed.ref.edits[0]))
    assert r2.left() - r.left() == pytest.approx(30, abs=1) and abs(r2.top() - r.top()) < 1
    ed.tool("text")
    p = m.to_page(QPointF(ed.c._page_rect(0).left() + 60, ed.c._page_rect(0).top() + 60))
    ed.click(p.x(), p.y())
    QTest.keyClicks(ed.c.editor, "dik")
    ed.win.set_mode("read")  # mod değişince yazı kaybolmaz
    assert ed.ref.edits[-1].text == "dik" and ed.ref.edits[-1].angle == 90
    assert not ed.win.view.reader.toolbar.isVisible()


def test_scroll_and_zoom_keep_editor(ed):
    ed.tool("text")
    ed.click(100, 300)
    QTest.keyClicks(ed.c.editor, "yaklas")
    ed.c.set_zoom(ed.c.zoom * 1.5)
    e = ed.c.editor
    corner = ed.c.mapper(ed.ref.uid).to_screen(QPointF(e.edit.x, e.edit.y))
    assert (QPointF(e.pos()) - corner).manhattanLength() < 4
    assert e.toPlainText() == "yaklas"


def screen(ed, box):
    """Ekranda, başka hiçbir şeye dokunmadan, alanda görünen renkler."""
    wait(400)
    r = ed.c.mapper(ed.ref.uid).to_screen(box).toRect()
    image = ed.c.viewport().grab(r).toImage()
    return [image.pixelColor(x, y).getRgb()[:3] for x in range(image.width()) for y in range(image.height())]


def reds(pixels):
    return sum(r > 180 and g < 90 and b < 90 for r, g, b in pixels)


def test_screen_updates_without_touching_anything(ed):
    wait(300)
    ed.tool("replace")
    ed.click(70, 125)
    ed.c.editor.setPlainText("yeni")
    ed.win.view.reader.object_bar.controls.colors.buttons[1].click()
    ed.click(450, 450)  # boşa tıkla
    e = ed.c.picked_edit()
    assert e.text == "yeni" and ed.c.editor is None
    box = ee.bounds(e)
    small = reds(screen(ed, box))
    assert small > 10
    bar = ed.win.view.reader.object_bar  # biten yazının ayarları yanında ve işe yarıyor
    assert bar.isVisible()
    bar.controls.size.setValue(40)
    assert reds(screen(ed, ee.bounds(ed.c.picked_edit()))) > small * 4
    bar.controls.family.menu().actions()[-1].trigger()
    assert ed.c.picked_edit().family == bar.controls.family.menu().actions()[-1].text()
    bar.controls.colors.buttons[4].click()
    assert reds(screen(ed, ee.bounds(ed.c.picked_edit()))) == 0


def test_drag_text_right_after_typing_and_with_grip(ed):
    ed.tool("text")
    ed.click(100, 300)
    QTest.keyClicks(ed.c.editor, "surukle")
    bar = ed.win.view.reader.object_bar
    assert bar.isVisible() and bar.grip.isVisible()
    x = ed.c.editor.edit.x
    bar.grip.moved.emit(QPointF(30, 0))  # yazarken taşı
    assert ed.c.editor.edit.x > x + 10
    ed.click(450, 450)
    e = ed.ref.edits[0]
    mid = ee.bounds(e).center()
    ed.drag((mid.x(), mid.y()), (mid.x() + 60, mid.y() - 40))  # araç değiştirmeden
    after = ed.ref.edits[0]
    assert after.x == pytest.approx(e.x + 60, abs=1) and after.y == pytest.approx(e.y - 40, abs=1)
    bar.grip.moved.emit(QPointF(0, 50))
    bar.grip.dropped.emit()
    assert ed.ref.edits[0].y > after.y + 20
    ed.tool("text")
    b = ee.bounds(ed.ref.edits[0]).center()
    ed.drag((b.x(), b.y()), (b.x() - 40, b.y()))  # Yazı Ekle açıkken de taşınır
    assert len(ed.ref.edits) == 1 and ed.c.editor is None


@pytest.mark.parametrize("tool", ["highlight", "underline", "strikeout", "squiggly",
                                  "rect", "ellipse", "line", "arrow", "ink", "blackout"])
def test_marks_show_while_drawing_and_at_once(ed, tool, monkeypatch):
    """Sayfanın yeniden çizimi hiç bitmese bile işlem ekranda görünür."""
    wait(400)
    ed.tool(tool)
    red = (1.0, 0.0, 0.0)
    for style in ed.c.styles.values():
        style["color"] = red
    monkeypatch.setattr(ed.c.renderer, "request", lambda *a: None)  # sonsuz yavaş bilgisayar
    a, b = ((62, 97), (130, 97)) if tool in rv.MARKUPS else ((200, 300), (330, 380))
    ends = ed.pos(*a), ed.pos(*b)
    area = QRectF(ends[0], ends[1]).normalized().adjusted(-6, -14, 6, 14).toRect()
    dark = tool == "blackout"

    def marked():
        im = ed.c.viewport().grab(area).toImage()
        colors = [im.pixelColor(x, y).getRgb()[:3] for x in range(im.width()) for y in range(im.height())]
        return sum(c == (0, 0, 0) for c in colors) if dark else reds(colors)
    assert marked() < 40
    ed.send(QEvent.Type.MouseButtonPress, ends[0], L)
    for k in range(1, 6):
        ed.send(QEvent.Type.MouseMove, ends[0] + (ends[1] - ends[0]) * k / 5, L)
    if not dark:
        assert marked() > 40  # sürüklerken
    ed.send(QEvent.Type.MouseButtonRelease, ends[1], Qt.MouseButton.NoButton)
    assert len(ed.ref.edits) == 1 and marked() > 40  # bırakır bırakmaz
    ed.tool("underline")
    ed.drag((62, 125), (130, 125))
    assert len(ed.ref.edits) == 2 and marked() > 40  # ikinci işlem ilkini silmez


def test_any_color(ed, monkeypatch):
    controls = ed.win.view.reader.toolbar.controls
    ed.tool("highlight")
    assert controls.highlights.isVisible() and controls.highlights.more.isVisible()
    for color in ("#123456", "#abcdef", "#fedcba", "#0a0b0c"):
        monkeypatch.setattr(rv, "ask_color", lambda *a, c=color: c)
        controls.highlights.more.click()
        assert rv.to_hex(ed.c.styles["highlight"]["color"]) == color
    assert [b.color for b in controls.highlights.extras] == ["#abcdef", "#fedcba", "#0a0b0c"]
    ed.drag((62, 97), (110, 97))
    assert rv.to_hex(ed.ref.edits[0].color) == "#0a0b0c"
    ed.tool("rect")
    monkeypatch.setattr(rv, "ask_color", lambda *a: "#102030")
    controls.fill.menu().actions()[-1].trigger()
    assert rv.to_hex(ed.c.styles["shape"]["fill"]) == "#102030"


def test_white_cover_really_deletes(ed, tmp_path):
    before = ed.ref.source.doc[0].get_text()
    ed.tool("whiteout")
    ed.drag((40, 85), (300, 105))
    e = ed.ref.edits[0]
    assert e.fill == (1.0, 1.0, 1.0)
    out = pymupdf.open(stream=pdf_bytes(ed.doc.pages, ed.doc.base))
    assert len(out[0].get_text()) < len(before)
    pix = out[0].get_pixmap()
    assert pix.pixel(170, 95) == (255, 255, 255)


def test_add_picture_anywhere(ed, tmp_path, monkeypatch):
    photo = tmp_path / "foto.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # telefon yan çekmiş
    Image.new("RGB", (3000, 2000), "red").save(photo, exif=exif)
    buttons = ed.win.view.reader.toolbar.buttons
    ed.tool("highlight")
    monkeypatch.setattr(rv.QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    buttons["image"].click()
    assert not ed.ref.edits and buttons["highlight"].isChecked()  # vazgeçince önceki araç kalır
    monkeypatch.setattr(rv.QFileDialog, "getOpenFileName", lambda *a, **k: (str(photo), ""))
    buttons["image"].click()
    e = ed.ref.edits[0]
    assert e.height > e.width and buttons["select"].isChecked() and len(e.data) < 200_000
    box = ee.bounds(e)
    ed.drag((box.center().x(), box.center().y()), (box.center().x() - 30, box.center().y() + 20))
    moved = ee.bounds(ed.ref.edits[0])
    assert abs(moved.x() - box.x() + 30) < 2 and abs(moved.y() - box.y() - 20) < 2
    page = pymupdf.open(stream=pdf_bytes(ed.doc.pages, ed.doc.base))[0]
    r, g, b = page.get_pixmap().pixel(int(moved.center().x()), int(moved.center().y()))
    assert r > 240 and g < 20 and b < 20
    bad = tmp_path / "bozuk.png"
    bad.write_bytes(b"degil")
    said = []
    monkeypatch.setattr(rv, "show_error", lambda _, text: said.append(text))
    monkeypatch.setattr(rv.QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    buttons["image"].click()
    assert "açılamadı" in said[0] and len(ed.ref.edits) == 1


PARAGRAPH = ("MADDE (1) Bu yönergenin amacı, örnek alanda yolcuların, personelin, hava aracı ve tesislerin güvenliğinin "
             "sağlanması ve hizmetlerin korunması için alınacak tedbirlerin bir parçası olarak kartlı geçiş sistemi kurmaktır.")


def rich_page(path):
    """Başlık, iki yana yaslı paragraf, maddeler ve tablo."""
    font = ee.font_file("Times New Roman", False, False)
    d = pymupdf.open()
    p = d.new_page()

    def box(y, high, text, align, size=11):
        p.insert_textbox((70, y, 525, y + high), text, fontsize=size, fontname="T", fontfile=font, align=align)
    box(50, 30, "ÖRNEK YÖNERGE", 1, 16)
    box(100, 20, "Amaç", 0)
    box(114, 90, PARAGRAPH, 3)
    box(290, 60, "a) Birinci madde.\nb) İkinci madde.", 0)
    for r, cells in enumerate((("Ad", "Adet"), ("Kalem", "3"))):
        for x, t in zip((70, 250), cells):
            p.insert_text((x, 380 + r * 16), t, fontsize=11, fontname="T", fontfile=font)
    d.new_page()
    d.save(path)
    return str(path)


GOOD = f"ÖRNEK YÖNERGE\n\nAmaç\n{PARAGRAPH}\n\na) Birinci madde.\nb) İkinci madde.\n\nAd\tAdet\nKalem\t3"


def test_copied_text_keeps_its_shape(win, tmp_path, monkeypatch):  # noqa: F811
    """Paragraf satır satır bölünmez; başlık, madde ve tablo ayrı kalır."""
    win.open_paths([rich_page(tmp_path / "A.pdf")])
    wait(100)
    reader, clip = win.view.reader, QApplication.clipboard()
    assert win.view.mode == "read"
    reader.canvas.copy_page()  # Oku ekranında, sağ tıkla, seçmeden
    assert clip.text() == GOOD
    clip.clear()
    reader.selection_bar.whole.click()
    assert clip.text() == GOOD
    # okurken fareyle seçme, çift tıklama ve bütün sayfa
    c = reader.canvas
    screen = Tester(win, c, tmp_path)
    screen.drag((72, 122), (500, 150))
    assert c.text_range and reader.selection_bar.isVisible()
    reader.selection_bar.copy.click()
    assert "\n" not in clip.text() and clip.text().startswith("MADDE (1) Bu yönergenin")
    reader.selection_bar.page.click()
    QTest.keyClick(c, Qt.Key.Key_C, CTRL)
    assert clip.text() == GOOD
    QTest.keyClick(c, Qt.Key.Key_Escape)
    assert not c.text_range and not reader.selection_bar.isVisible() and not win.view.document.dirty
    # yazısı olmayan sayfada çözüm önerir
    asked = []
    monkeypatch.setattr(mw, "ask", lambda *a, **k: asked.append(a[1]))
    c.go_to(1)
    wait(50)
    reader.canvas.copy_page()
    assert "taranmış" in asked[0]


def test_scanned_text_is_copied_in_shape(tmp_path):
    from dataclasses import replace
    from core.ocr import recognize
    from core.pdf_document import Source, load_source
    source = load_source(rich_page(tmp_path / "A.pdf"))
    d = pymupdf.open()
    d.new_page().insert_image((0, 0, 595, 842), pixmap=source.doc[0].get_pixmap(dpi=200))
    ref = Source(d.tobytes(), "tarama.pdf").refs()[0]
    text = ee.PageText(replace(ref, edits=(recognize(ref, lambda: False),), look=10 ** 9)).flowing()
    assert PARAGRAPH in text and "Kalem\t3" in text and "a) Birinci madde.\nb) İkinci madde." in text
