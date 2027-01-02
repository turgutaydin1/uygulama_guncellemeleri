"""Arayüz testleri: gerçek fare, klavye ve bırakma olaylarıyla."""
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QEventLoop, QMimeData, QPoint, QPointF, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import recovery, settings, signatures  # noqa: E402
from ui import main_window as mw  # noqa: E402
from ui.theme import theme  # noqa: E402

L, NONE, CTRL, SHIFT = (Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                        Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier)


def wait(ms):
    """QTest.qWait Python kilidini bırakmaz ve arka plan çizimini durdurur; gerçek olay döngüsü kullan."""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    return app


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    monkeypatch.setattr(settings, "_store",
                        lambda: QSettings(str(tmp_path / "ayar.ini"), QSettings.Format.IniFormat))
    errors = []
    monkeypatch.setattr(signatures, "folder", lambda: tmp_path)
    (tmp_path / "kurtarma").mkdir()
    monkeypatch.setattr(recovery, "folder", lambda: tmp_path / "kurtarma")
    monkeypatch.setattr(sys, "excepthook", lambda *a: errors.append(a))
    monkeypatch.setattr(mw, "show_error", lambda parent, text: errors.append(text))
    saved = []
    monkeypatch.setattr(mw, "show_saved", lambda parent, paths, note="": saved.append((paths, note)))
    theme.apply("light")
    settings.set_check_updates(False)  # açılıştaki güncelleme sorusu testleri bekletmesin, ağa çıkılmasın
    window = mw.MainWindow()
    window.saved = saved
    window.errors = errors
    window.show()
    QTest.qWaitForWindowExposed(window)
    yield window
    monkeypatch.setattr(mw, "ask", lambda *a, **k: "drop")
    window.close()
    wait(20)
    assert not errors


def make(path, n=6, tag="A"):
    d = pymupdf.open()
    for i in range(n):
        d.new_page().insert_text((50, 60), f"{tag}{i + 1} ortak kelime")
    d.save(path)
    return str(path)


def order(document):
    return [f"{Path(p.source.name).stem[0]}{p.index + 1}" for p in document.pages]


def desk(win, path, mode="edit"):
    win.open_paths([path], mode)
    wait(30)
    return win.view.desk, win.view.desk.canvas


def center(canvas, i):
    r = canvas.card_rect(i)
    return QPoint(round(r.center().x()), round(r.top() + 60))


def click(canvas, pos, mods=NONE):
    QTest.mouseMove(canvas.viewport(), pos)
    QTest.mouseClick(canvas.viewport(), L, mods, pos)


def drag(canvas, start, end):
    vp = canvas.viewport()

    def send(kind, pos, button, buttons):
        QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(pos), vp.mapToGlobal(QPointF(pos)), button, buttons, NONE))
    send(QEvent.Type.MouseButtonPress, start, L, L)
    for k in range(1, 6):
        send(QEvent.Type.MouseMove, start + (end - start) * k / 5, Qt.MouseButton.NoButton, L)
    send(QEvent.Type.MouseButtonRelease, end, L, Qt.MouseButton.NoButton)


def drop(target, pos, paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    act = Qt.DropAction.CopyAction
    QApplication.sendEvent(target, QDragEnterEvent(QPoint(pos), act, mime, L, NONE))
    QApplication.sendEvent(target, QDragMoveEvent(pos, act, mime, L, NONE))
    QApplication.sendEvent(target, QDropEvent(QPointF(pos), act, mime, L, NONE))
    wait(150)


def button_pos(canvas, i, k):
    return canvas._button_rects(i)[k].center().toPoint()


def test_home_and_tabs(win, tmp_path):
    assert win.stack.currentWidget() is win.home and not win.ribbon.isVisible()
    a, b = make(tmp_path / "A.pdf"), make(tmp_path / "B.pdf", tag="B")
    win.open_paths([a, b, a])
    assert win.tabs.count() == 2 and win.view.document.title == "A.pdf"
    assert win.ribbon.isVisible() and win.ribbon.height() == 80 and win.tabs.height() == 36
    QTest.mouseClick(win.home_button, L)
    assert win.view is None
    QTest.mouseClick(win.tabs, L, NONE, win.tabs.tabRect(0).center())
    assert win.view.document.title == "A.pdf"
    QTest.mouseClick(win.tabs, L, NONE, win.tabs.tabRect(1).center())
    assert win.view.document.title == "B.pdf"
    win._close_current()
    win._close_current()
    assert win.view is None and win.tabs.count() == 0
    assert settings.recent_files()[0].endswith("B.pdf")
    theme.apply("dark")  # kapanmış sekmelerin bileşenleri hata vermemeli
    theme.apply("light")


def test_drag_reorder_and_undo(win, tmp_path):
    _, c = desk(win, make(tmp_path / "A.pdf"))
    doc = win.view.document
    second = c.card_rect(1)
    drag(c, center(c, 3), QPoint(round(second.left()) + 10, round(second.center().y())))
    assert order(doc) == ["A1", "A4", "A2", "A3", "A5", "A6"]
    click(c, center(c, 0))
    click(c, center(c, 2), CTRL)
    last = c.card_rect(5)
    drag(c, center(c, 0), QPoint(round(last.right()) - 5, round(last.center().y())))
    assert order(doc) == ["A4", "A3", "A5", "A6", "A1", "A2"]
    QTest.keyClick(c, Qt.Key.Key_Z, CTRL)
    QTest.keyClick(c, Qt.Key.Key_Z, CTRL)
    assert order(doc) == [f"A{i}" for i in range(1, 7)] and not doc.dirty


def test_hover_buttons_and_floating_bar(win, tmp_path):
    d, c = desk(win, make(tmp_path / "A.pdf"))
    doc = win.view.document
    click(c, button_pos(c, 1, 0))
    assert doc.pages[1].rotation == 90
    click(c, button_pos(c, 0, 1))
    assert len(doc.pages) == 5
    click(c, center(c, 0))
    click(c, center(c, 2), CTRL)
    assert d.bar.isVisible() and d.bar.label.text() == "2 sayfa seçili"
    click(c, center(c, 0))
    click(c, center(c, 3), SHIFT)
    assert len(c.selected) == 4
    d.bar.new_pdf.emit()
    assert win.tabs.count() == 2 and len(win.view.document.pages) == 4 and win.view.document.dirty
    win.tabs.setCurrentIndex(0)
    QTest.keyClick(c, Qt.Key.Key_Delete)
    assert len(doc.pages) == 1 and len(c.selected) == 1 and not c.chosen  # kalan sayfa seçili görünür
    QTest.keyClick(c, Qt.Key.Key_A, CTRL)
    QTest.keyClick(c, Qt.Key.Key_Delete)
    assert len(doc.pages) == 1 and "en az bir" in win.toast.text()


def test_drop_files_between_pages(win, tmp_path):
    _, c = desk(win, make(tmp_path / "A.pdf", 3), "merge")
    b = make(tmp_path / "B.pdf", 2, "B")
    Image.new("RGB", (300, 200), "red").save(tmp_path / "F.png")
    r = c.card_rect(0)
    pos = QPoint(round(r.right()) + 20, round(r.center().y()))
    drop(c.viewport(), pos, [b, tmp_path / "F.png"])
    assert order(win.view.document) == ["A1", "B1", "B2", "F1", "A2", "A3"]
    (tmp_path / "x.zip").write_bytes(b"x")
    drop(c.viewport(), pos, [tmp_path / "x.zip"])
    assert "desteklenmiyor" in win.toast.text() and len(win.view.document.pages) == 6


def test_save_flow(win, tmp_path, monkeypatch):
    path = make(tmp_path / "A.pdf")
    _, c = desk(win, path)
    assert not win.save_button.isEnabled()
    win.view.document.delete([win.view.document.pages[0].uid])
    assert win.save_button.isEnabled() and win.tabs.tabText(0).startswith("•")
    QTest.keyClick(c, Qt.Key.Key_S, CTRL)
    assert pymupdf.open(path).page_count == 5 and not win.save_button.isEnabled()
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "Yeni"), ""))
    assert win.save_as() and (tmp_path / "Yeni.pdf").exists() and win.view.document.title == "Yeni.pdf"
    win.view.document.delete([win.view.document.pages[0].uid])
    monkeypatch.setattr(mw, "ask", lambda *a, **k: None)
    assert not win.close_view(win.view) and win.tabs.count() == 1


def test_password_flow(win, tmp_path, monkeypatch):
    d = pymupdf.open()
    d.new_page()
    p = str(tmp_path / "S.pdf")
    d.save(p, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="ş1", owner_pw="ş1")
    answers, asked = ["yanlış", "ş1"], []
    monkeypatch.setattr(mw, "ask_password", lambda w, n, wrong, text="": asked.append(wrong) or answers.pop(0))
    win.open_paths([p])
    assert asked == [False, True] and win.view
    win._close_current()
    monkeypatch.setattr(mw, "ask_password", lambda *a: None)
    win.open_paths([p])
    assert win.view is None


def test_reader_zoom_search(win, tmp_path):
    win.open_paths([make(tmp_path / "A.pdf", 40)])
    reader = win.view.reader
    canvas = reader.canvas
    wait(300)
    page = win.view.document.pages[0]
    assert canvas.renderer.get(page, canvas._target(0)) is not None
    old = canvas.zoom
    pos = QPointF(canvas.viewport().rect().center())
    canvas.verticalScrollBar().setValue(5000)
    before = canvas._anchor(pos.y())
    QApplication.sendEvent(canvas.viewport(), QWheelEvent(
        pos, canvas.viewport().mapToGlobal(pos), QPoint(), QPoint(0, 240), Qt.MouseButton.NoButton, CTRL,
        Qt.ScrollPhase.NoScrollPhase, False))
    after = canvas._anchor(pos.y())
    assert canvas.zoom > old and before[0] == after[0] and abs(before[1] - after[1]) < 0.01
    canvas.verticalScrollBar().setValue(0)
    QTest.keyClick(canvas, Qt.Key.Key_F, CTRL)
    assert reader.search.isVisible()
    QTest.keyClicks(reader.search.edit, "ORTAK")
    wait(700)
    assert reader.search.count.text() == "1 / 40"
    QTest.keyClick(reader.search.edit, Qt.Key.Key_Return)
    assert reader.search.count.text() == "2 / 40"
    QTest.keyClick(reader.search.edit, Qt.Key.Key_Return, SHIFT)
    QTest.keyClick(reader.search.edit, Qt.Key.Key_Return, SHIFT)
    assert reader.search.count.text() == "40 / 40" and 39 in canvas.visible()
    QTest.keyClick(reader.search.edit, Qt.Key.Key_Escape)
    assert not reader.search.isVisible() and not canvas.hits


def test_merge_from_home(win, tmp_path):
    a, b = make(tmp_path / "A.pdf", 2), make(tmp_path / "B.pdf", 2, "B")
    win.merge_paths([a, b])
    doc = win.view.document
    assert order(doc) == ["A1", "A2", "B1", "B2"] and doc.path is None and doc.dirty
    assert win.view.mode == "merge"


def test_drop_on_home(win, tmp_path):
    drop(win, QPoint(600, 300), [make(tmp_path / "A.pdf")])
    assert win.view.document.title == "A.pdf"


def test_print_dialog(win, tmp_path):
    from PySide6.QtPrintSupport import QPrinter
    from ui.printing import PrintDialog, print_sheets
    d = pymupdf.open(make(tmp_path / "A.pdf", 4))
    d.new_page(width=842, height=595).insert_text((60, 60), "yatay")
    d.save(tmp_path / "C.pdf")
    win.open_paths([str(tmp_path / "C.pdf")])
    doc = win.view.document
    doc.rotate([doc.pages[1].uid])
    dialog = PrintDialog(win, doc, 2, [0, 1])

    def pick(box, value):
        box.setCurrentIndex(box.findData(value))

    def go(name):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFileName(str(tmp_path / name))
        printer.setPageSize(dialog.paper.currentData())
        assert print_sheets(win, printer, dialog.sheets, dialog.color.currentData())
        return pymupdf.open(tmp_path / name)
    assert [s.landscape for s in dialog.sheets] == [False, True, False, False, True]
    out = go("hepsi.pdf")
    assert [p.rect.width > p.rect.height for p in out] == [False, True, False, False, True]
    assert abs(out[0].rect.width - 595) < 2
    dark = [i for i, v in enumerate(out[0].get_pixmap(dpi=72, colorspace=pymupdf.csGRAY).samples) if v < 120]
    assert abs(min(i // 595 for i in dark) - 51) < 14  # yazı kâğıtta da aynı yerde
    pick(dialog.which, "current")
    assert len(dialog.sheets) == 1 and dialog.sheets[0].items[0][0] is doc.pages[2]
    pick(dialog.which, "selected")
    assert len(dialog.sheets) == 2
    pick(dialog.which, "range")
    dialog.range.setText("1-3, 9")
    assert not dialog.sheets and not dialog.go.isEnabled()
    dialog.range.setText("5, 1-3")
    assert [doc.pages.index(s.items[0][0]) for s in dialog.sheets] == [4, 0, 1, 2]
    pick(dialog.which, "all")
    pick(dialog.per_sheet, 2)
    assert len(dialog.sheets) == 3 and dialog.sheets[0].landscape and len(dialog.sheets[2].items) == 1
    pick(dialog.color, True)
    pix = go("iki.pdf")[0].get_pixmap(dpi=40)
    assert all(pix.samples[i] == pix.samples[i + 1] for i in range(0, len(pix.samples), 3))
    pick(dialog.per_sheet, 1)
    pick(dialog.scale, "custom")
    dialog.percent.setValue(50)
    assert abs(dialog.sheets[0].items[0][1].width() - 297.5) < 1
    dialog.show()
    wait(50)
    dialog.next.click()
    assert "2 / 5" in dialog.counter.text()
    dialog.reject()


def test_print_square_page_on_pdf_printer(win, tmp_path, monkeypatch):
    from ui.printing import PrintDialog, print_sheets
    d = pymupdf.open()
    for _ in range(2):
        d.new_page(width=1080, height=1080).insert_text((60, 60), "kare", fontsize=40)
    d.save(tmp_path / "K.pdf")
    win.open_paths([str(tmp_path / "K.pdf")])
    monkeypatch.setattr(PrintDialog, "_virtual", lambda self: True)
    dialog = PrintDialog(win, win.view.document, 0)
    dialog.printers = [1]
    dialog.refresh()
    assert dialog.paper.currentText() == "Belgeyle aynı boyut" and not dialog.note.text()
    place, cell = dialog.sheets[0].items[0][1:]
    assert place.width() > 1040 and dialog.sheets[0].size.width() == dialog.sheets[0].size.height()
    dialog.resize(900, 640)
    dialog.show()
    wait(100)
    dialog.grab().save(str(tmp_path.parent / "yazdir.png"))
    dialog.printer.setOutputFileName(str(tmp_path / "o.pdf"))
    copies = dialog._configure()
    assert print_sheets(win, dialog.printer, dialog.sheets, False, copies)
    out = pymupdf.open(tmp_path / "o.pdf")
    assert len(out) == 2 and abs(out[1].rect.width - 1080) < 2 and abs(out[1].rect.height - 1080) < 2
    dialog.paper.setCurrentIndex(next(i for i in range(dialog.paper.count()) if dialog.paper.itemText(i) == "A4"))
    assert "kare" in dialog.note.text()
    dialog.reject()


def test_save_as_formats(win, tmp_path, monkeypatch):
    pytest.importorskip("pdf2docx")
    _, c = desk(win, make(tmp_path / "A.pdf", 3))
    doc = win.view.document
    doc.rotate([doc.pages[0].uid])
    pick = {}

    def dialog(parent, title, start, filters, selected, options):
        pick["start"], pick["selected"] = start, selected
        return pick["name"], pick.get("filter") or selected
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", dialog)
    pick["name"] = str(tmp_path / "Cikti")
    actions = win.save_as_menu.actions()
    assert len(actions) == 5
    for action, ext in zip(actions[1:3], ("docx", "xlsx")):
        action.trigger()
        assert (tmp_path / f"Cikti.{ext}").exists() and ext in pick["selected"]
    actions[3].trigger()
    assert (tmp_path / "Cikti_03.jpg").exists() and len(win.saved[-1][0]) == 3
    assert doc.dirty and doc.title == "A.pdf"  # dışa aktarma PDF'i kaydetmiş sayılmaz
    asked = []
    monkeypatch.setattr(mw, "ask", lambda *a, **k: asked.append(a[1]))
    before = (tmp_path / "Cikti.docx").stat().st_mtime_ns
    actions[1].trigger()
    assert "zaten var" in asked[0] and (tmp_path / "Cikti.docx").stat().st_mtime_ns == before
    c.set_selection([doc.pages[1].uid])  # seçili sayfalar dönüştürme penceresine geçer
    seen = []
    monkeypatch.setattr(mw.ConvertDialog, "exec", lambda d: seen.append(d._pages()) or 0)
    win.view.desk.bar.convert.emit()
    assert seen == [[1]]


def test_ribbon_fits_minimum_width(win, tmp_path):
    win.open_paths([make(tmp_path / "A.pdf")])
    win.resize(win.minimumSize())
    wait(50)
    assert win.ribbon.minimumSizeHint().width() <= win.width()
    assert win.width() == win.minimumWidth()
    assert all(b.isVisible() and b.toolTip() for b in win.big.values())  # dar pencerede de hepsi yerinde
    win.resize(2048, 800)
    wait(50)
    assert all(b.text().strip() for b in win.big.values())  # geniş pencerede hepsinin adı yazar


def test_view_bar(win, tmp_path):
    win.open_paths([make(tmp_path / "A.pdf", 12)])
    wait(50)
    reader = win.view.reader
    bar, c = reader.view_bar, reader.canvas
    assert bar.isVisible() and bar.y() >= c.geometry().bottom()  # altta, sayfaya binmeden
    assert c.fit == "page" and c._sizes[0][1] <= c.viewport().height()  # açılışta tam bir sayfa görünür
    assert c._sizes[0][1] > c.viewport().height() * 0.9
    win.set_mode("edit")
    assert not bar.isVisible()
    win.set_mode("read")
    edit = bar.zoom.lineEdit()
    for typed, zoom in (("137", 1.37), ("%60", 0.6), ("9999", 5.0), ("3", 0.1)):
        edit.setFocus()
        edit.selectAll()
        QTest.keyClicks(edit, typed)
        QTest.keyClick(edit, Qt.Key.Key_Return)
        assert abs(c.zoom - zoom) < 0.001 and bar.zoom.currentText() == f"%{round(zoom * 100)}"
    bar.zoom.activated.emit(bar.zoom.findData(100))
    assert c.zoom == 1.0
    bar.step(1)
    assert c.zoom == 1.25
    bar.step(-1)
    bar.page.setFocus()
    bar.page.selectAll()
    QTest.keyClicks(bar.page, "7")
    QTest.keyClick(bar.page, Qt.Key.Key_Return)
    assert c.current_page() == 6
    bar.page_button.click()
    assert c.current_page() == 6 and c._sizes[6][1] <= c.viewport().height()
    win.resize(win.width(), win.height() - 120)
    wait(50)
    assert c._sizes[6][1] <= c.viewport().height()  # pencere küçülünce de sığar
    bar.width_button.click()
    assert abs(c._sizes[0][0] - (c.viewport().width() - 32)) <= 2 and c.current_page() == 6
    QTest.keyClick(c, Qt.Key.Key_1, CTRL)
    assert c.zoom == 1.0


def test_page_group_in_ribbon(win, tmp_path):
    """Sayfa Düzenle'nin altındaki düğmeler: okurken ekrandaki sayfaya, sayfalar açıkken seçili olana uygular."""
    d = pymupdf.open()
    for _ in range(3):
        d.new_page()
    d.save(tmp_path / "U.pdf")
    win.open_paths([tmp_path / "U.pdf"])
    pages = win.view.document.pages
    win.big["page-delete"].click()  # okurken ekrandaki sayfa silinir, ekran değişmez
    assert win.view.mode == "read" and [p.uid for p in win.view.document.pages] == [p.uid for p in pages[1:]]
    win.view.document.undo()
    win.set_mode("edit")
    win.view.desk.canvas.set_selection(())
    win.big["page-delete"].click()  # seçim bırakılmış: önce hangisi olduğunu gösterir
    assert len(win.view.document.pages) == 3
    win.view.desk.canvas.set_selection([pages[1].uid])
    win.big["page-rotate"].click()
    assert win.view.document.pages[1].rotation == 90 and win.view.document.pages[0].rotation == 0
    win.big["page-duplicate"].click()
    assert len(win.view.document.pages) == 4
    win.view.desk.canvas.set_selection([pages[1].uid])
    win.big["page-delete"].click()
    assert len(win.view.document.pages) == 3


def test_one_page_document_is_told_at_once(win, tmp_path):
    """Tek sayfada sıralanacak ve silinecek bir şey yok: ekran değişmeden söylenir."""
    d = pymupdf.open()
    d.new_page()
    d.save(tmp_path / "Tek.pdf")
    win.open_paths([tmp_path / "Tek.pdf"])
    mode, said = win.view.mode, []
    win.notify = lambda text, *a: said.append(text)
    for key in ("page-sort", "page-delete", "page-split"):
        win.big[key].click()
    assert len(said) == 3 and all("tek sayfa" in text for text in said)
    assert win.view.mode == mode and len(win.view.document.pages) == 1


def test_merge_and_split_are_shown_once(win, tmp_path):
    assert "merge" not in win.big and "split" not in win.big
    d = pymupdf.open()
    d.new_page()
    d.save(tmp_path / "B.pdf")
    win.open_paths([tmp_path / "B.pdf"])
    win.big["page-merge"].click()
    assert win.view.mode == "merge" and win.big["page-merge"].isChecked() and not win.big["edit"].isChecked()
    win.big["read"].click()
    assert win.view.mode == "read" and not win.big["page-merge"].isChecked()
