"""Menüleri Düzenle: sıra değişir, saklanır, hiçbir düğme kaybolmaz."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from core import settings
from core.menu_order import arranged, moved
from tests.test_faz3 import app, make, wait, win  # noqa: F401
from ui.main_window import MainWindow


def drag(surface, widget, to):
    start = widget if isinstance(widget, QPoint) else widget.mapTo(surface._host, widget.rect().center())
    QTest.mousePress(surface, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(surface, start + QPoint(8, 8))
    QTest.mouseMove(surface, to)
    QTest.mouseRelease(surface, Qt.MouseButton.LeftButton, pos=to)
    wait(60)


def before(surface, widget, vertical=False):
    return widget.mapTo(surface._host, widget.rect().center()) + (QPoint(0, -5) if vertical else QPoint(-8, 0))


def test_order_survives_new_and_removed_buttons():
    assert arranged("abcd", ["c", "a"]) == ["c", "d", "a", "b"]          # yeniler komşusunun yanına girer
    assert arranged("abc", ["x", "b", "b", 5]) == ["a", "b", "c"]          # bozuk kayıt zarar vermez
    assert arranged("abc", None) == arranged("abc", "cba") == ["a", "b", "c"]
    assert moved("abcd", "d", "b") == ["a", "d", "b", "c"] and moved("abc", "a", None) == ["b", "c", "a"]


def test_default_order(win):  # noqa: F811
    shown = [k for k in win._top_order if not k.startswith("line-")]
    assert shown == ["file", "blank", "read", "pages", "annotate", "convert", "compare", "everywhere", "form", "stamp", "clean",
                     "redact", "batch", "compress", "sign", "ocr", "lock", "scan", "gap", "undo", "revert", "search",
                     "save-as", "share", "save"]


def test_drag_save_and_restore(win, tmp_path, monkeypatch):  # noqa: F811
    win.resize(2048, 1000)
    win.open_paths([make(tmp_path / "A.pdf", 3)])
    wait(60)
    first = (list(win._top_order), list(win._page_order), list(win.view.reader.column.order))
    clicked = []
    win.big["sign"].clicked.connect(lambda: clicked.append(1))
    win.start_arranging()
    wait(80)
    top, side = win._arranging["surfaces"]
    column = win.view.reader.column
    drag(top, win.big["sign"], before(top, win.big["read"]))
    drag(top, win.big["page-sort"], before(top, win.big["page-merge"]))
    shapes = column.cards["tools:rect"]
    drag(side, shapes.rows["ink"], before(side, shapes.rows["rect"], True))
    drag(side, column.cards["tools:note"].mapTo(side._host, QPoint(60, 8)), QPoint(60, 3))
    assert win._top_order[:3] == ["file", "blank", "sign"] and win._page_order[0] == "page-sort"
    assert shapes.order[0] == "ink" and column.order[0] == "tools:note"
    drag(top, win.big["save"], before(top, win.big["read"]))     # Kaydet yerinden oynamaz
    drag(top, win.big["stamp"], QPoint(40, 400))                  # dışarı bırakmak vazgeçmektir
    assert win._top_order[:3] == ["file", "blank", "sign"] and win._top_order[-1] == "save"
    assert not clicked and not win.top_bar.isEnabled()
    assert sorted(win._top_order) == sorted(first[0])             # hiçbir düğme kaybolmadı
    win.end_arranging(True)
    assert win.view.mode == "read" and win.top_bar.isEnabled() and win.view.reader.canvas.isEnabled()
    win.open_paths([make(tmp_path / "B.pdf", 1)])                 # sonradan açılan belge de aynı düzende
    assert win.view.reader.column.order[0] == "tools:note"
    other = MainWindow()                                          # program yeniden açılınca da
    assert other._top_order[:3] == ["file", "blank", "sign"]
    other.close()
    win.start_arranging()
    win.arrange_bar.reset.click()
    assert (win._top_order, win._page_order, win.view.reader.column.order) == first
    win.arrange_bar.cancel.click()
    assert win._top_order[2] == "sign"                            # vazgeçince kayıtlı düzen durur
    win.start_arranging()
    win.arrange_bar.reset.click()
    win.arrange_bar.save.click()
    assert (win._top_order, win._page_order, win.view.reader.column.order) == first


def test_works_without_an_open_document(win):  # noqa: F811
    assert not win.views
    win.start_arranging()
    assert len(win.views) == 1 and win.ribbon.isVisible() and win.view.reader.starter.isHidden()
    win.arrange_bar.cancel.click()
    assert not win.views and not win.ribbon.isVisible() and win.arrange_bar.isHidden()
