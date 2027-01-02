"""Sayfa çubuğu: altta, solda veya sağda durur, sayfaya binmez, kullanılmayınca gizlenir."""
from PySide6.QtCore import QPoint, QRectF
from PySide6.QtTest import QTest

from core import settings
from tests.test_faz3 import L, NONE, app, make, wait, win  # noqa: F401


def test_places_never_cover_the_page(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 4)])
    wait(60)
    reader = win.view.reader
    bar, c = reader.view_bar, reader.canvas
    assert reader.place == "bottom" and not reader.column.isVisible() and c.x() == 0
    for mode in ("read", "annotate"):
        win.set_mode(mode)
        assert reader.column.isVisible() == (mode == "annotate")
        for place in ("right", "left", "bottom"):
            settings.set_view_place(place)
            reader.place_view()
            wait(40)
            at = bar.mapTo(reader, QPoint(0, 0))
            assert bar.isVisible() and bar.width() > 150 and not bar.geometry().translated(at - bar.pos()).intersects(c.geometry())
            assert reader.column.isAncestorOf(bar) == (place == "left")
            bar.fit("width")
            assert c.fit == "width" and bar.width_button.isChecked()
            bar.fit("page")


def test_hides_and_comes_back(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 4)])
    wait(60)
    reader = win.view.reader
    bar, c = reader.view_bar, reader.canvas
    bar._rest.setInterval(60)
    bar.wake()
    page = c._page_rect(0)
    bar.page.setFocus()  # sayfa numarası yazılırken gizlenmez
    wait(200)
    assert bar.isVisible()
    c.setFocus()
    wait(200)
    assert not bar.isVisible() and c._page_rect(0) == page  # sayfa yerinden oynamaz
    QTest.mouseMove(c.viewport(), QPoint(50, 50))
    QTest.mouseMove(c.viewport(), QPoint(90, 90))
    assert bar.isVisible()
    settings.set_view_hides(False)
    reader.place_view()
    wait(200)
    assert bar.isVisible()


def test_bookmarks_and_full_screen_on_top(win, tmp_path):  # noqa: F811
    assert not win.marks_button.isVisible()  # Ana Sayfa'da gereksiz
    win.open_paths([make(tmp_path / "A.pdf", 4)])
    panel = win.view.reader.panel
    assert win.marks_button.isVisible() and win.full_button.isVisible()
    win.marks_button.click()
    assert panel.isVisible() and win.marks_button.isChecked() and panel.x() == 0
    win.marks_button.click()
    assert not panel.isVisible() and not win.marks_button.isChecked()
    win.set_mode("edit")
    win.marks_button.click()
    assert win.view.mode == "read" and panel.isVisible()


def test_floating_bars_stay_above(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "A.pdf", 2)], "annotate")
    wait(60)
    reader = win.view.reader
    c = reader.canvas
    c.set_tool("area")
    c.area = (win.view.document.pages[0].uid, QRectF(100, 780, 200, 50))
    c.area_changed.emit()
    assert reader.area_menu.isVisible() and not reader.area_menu.geometry().intersects(reader.view_bar.geometry())
