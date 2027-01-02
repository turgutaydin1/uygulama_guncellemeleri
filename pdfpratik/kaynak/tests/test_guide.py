"""Kılavuz, ipuçları, sekmeler, sayfa gezme ve her yerde kapatma."""
import re
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import areas, batch, settings, shell  # noqa: E402
from core.config import UPDATES_ON, CONTACT_EMAIL, SVG_ICONS_DIR  # noqa: E402
from core.guide import BY_KEY, TOPICS, text_of  # noqa: E402
from core.pdf_document import load_source  # noqa: E402
from core.tips import TIPS, key_for_tool  # noqa: E402
from tests.test_ui import L, NONE, app, make, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402
from ui.home_page import GROUPS, WIDE  # noqa: E402
from ui.side_column import SideRow
from ui.widgets import Button  # noqa: E402
from ui.reader_view import TOOLS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def plain(text):
    return re.sub(r"\W+", " ", text.replace("&&", "&")).strip().lower()


# ---------------------------------------------------------------- kılavuz güncel mi

def test_guide_covers_every_function(win, tmp_path):  # noqa: F811
    """Yeni düğme, menü veya araç eklenip kılavuza yazılmazsa bu test düşer."""
    guide = plain(" ".join(map(text_of, TOPICS)))
    win.open_paths([make(tmp_path / "A.pdf")])
    win.view_rows = [*win.view.reader.findChildren(SideRow), win.marks_button, win.full_button, *win.view.reader.selection_bar.findChildren(Button)]
    names = [row[2] for _, rows in GROUPS for row in rows] + [row[2] for row in WIDE] + [name for _, name, _ in TOOLS.values()]
    for menu in (win.file_menu, win.convert_menu, win.save_as_menu, win.help_menu, win.share_menu):
        names += [a.text() for a in menu.actions() if not a.isSeparator()]
    names += [b.accessibleName() for b in win.big.values()]
    names += [b.accessibleName() for b in win.view_rows]
    names += [*shell.ACTIONS.values(), *(text for text, _ in batch.JOBS.values())]
    missing = sorted({n for n in names if plain(n) not in guide})
    assert not missing, f"Kılavuzda anlatılmayan işlevler: {missing}"


def test_guide_pictures_and_links():
    for t in TOPICS:
        assert (SVG_ICONS_DIR / f"{t.icon}.svg").exists(), t.icon
        if t.image:
            path = ROOT / "assets" / "guide" / f"{t.image}.png"
            assert path.exists(), f"python tools/kilavuz_resimleri.py çalıştır: {t.image}"
            assert min(Image.open(path).size) > 300 and t.marks
        assert t.steps or t.marks or t.table
    for key, (text, topic) in TIPS.items():
        assert topic in BY_KEY and 20 < len(text) < 160, key
    assert all(key_for_tool(tool) in TIPS for tool in TOOLS)


def test_guide_window(win):  # noqa: F811
    win.show_guide("karart")
    g = win.guide
    wait(200)
    assert g.isVisible() and "Toplu Karartma" in g.page.toPlainText() and "Nasıl yapılır" in g.page.toPlainText()
    g.search.setText("parola")
    assert g.list.currentItem().text() in ("Şifrele / Kilit Aç", "Sık sorulanlar")
    g.search.setText("KÜÇÜLTME")
    assert "Sıkıştır" in g.list.currentItem().text()
    g.search.setText("zzzz")
    assert g.empty.isVisible()
    win.home.function_clicked.emit("guide")
    assert win.guide is g
    g.close()


def test_help_in_top_bar_and_settings(win, monkeypatch):  # noqa: F811
    from ui.settings_dialog import SettingsDialog
    win.help_menu.actions()[0].trigger()
    assert win.guide.isVisible()
    win.guide.close()
    monkeypatch.setattr(SettingsDialog, "exec", lambda d: d.guide_button.click())
    win._settings()
    wait(50)
    assert win.guide.isVisible()
    win.guide.close()
    opened = []
    monkeypatch.setattr(win, "_about", lambda: opened.append(1))
    monkeypatch.setattr(SettingsDialog, "exec", lambda d: d.about_button.click())
    win._settings()
    wait(50)
    assert opened == [1]


def test_every_home_function_starts(win, tmp_path, monkeypatch):  # noqa: F811
    """Ana Sayfa'daki her işlev dosyayı sorar ve kendi işini açar."""
    from ui import main_window as mw
    path = make(tmp_path / "A.pdf")
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", lambda *a, **k: (path, ""))
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileNames", lambda *a, **k: ([path], ""))
    ran = []
    for name in ("_sign", "_compress", "_stamp", "_fill_form", "_split", "_pick_area", "_compare", "_batch", "_scan", "_pdf_from_file", "_ocr", "_new_blank"):
        monkeypatch.setattr(win, name, lambda *a, n=name: ran.append(n))
    monkeypatch.setattr(win, "_security", lambda tab="encrypt": ran.append(tab))
    monkeypatch.setattr(win, "_convert", lambda fmt: ran.append(fmt))
    for _, rows in GROUPS:
        for key, *_ in rows:
            before = len(ran)
            win.show_home()
            win._home_function(key)
            if key in ("edit", "annotate", "merge"):
                assert win.view.mode == key
            else:
                assert len(ran) == before + 1, key
            for v in list(win.views):
                v.document.mark_saved(None, v.document.pages)
                win.close_view(v)


# ---------------------------------------------------------------- ipuçları

def test_tips(win, tmp_path):  # noqa: F811
    from ui.settings_dialog import SettingsDialog
    assert not win.tip.isVisible()  # Ana Sayfa'da yok
    win.open_paths([make(tmp_path / "A.pdf")])
    assert win.tip.isVisible() and win.tip.key == "read"
    win.set_mode("annotate")
    win.view.reader.toolbar.buttons["highlight"].click()
    assert win.tip.key == "highlight" and win.rect().contains(win.tip.geometry())
    win.tip.close_button.click()
    assert not win.tip.isVisible()
    win.view.reader.toolbar.buttons["underline"].click()
    assert not win.tip.isVisible()  # kapatılan ipucu bir daha çıkmaz
    win.view.reader.toolbar.buttons["area"].click()
    assert win.tip.isVisible()
    dialog = SettingsDialog(win)
    dialog.tips_box.setChecked(False)
    win._show_tip()
    assert not win.tip.isVisible() and not settings.tips_on()
    dialog.tips_again.click()
    assert settings.tips_on() and not settings.closed_tips()


# ---------------------------------------------------------------- iletişim

def test_contact_and_no_dead_links(win):  # noqa: F811
    from ui.about_dialog import AboutDialog
    from ui.settings_dialog import SettingsDialog
    about = AboutDialog(win)
    about.show()
    text = " ".join(x.text() for x in about.findChildren(QLabel))
    assert CONTACT_EMAIL == "turgutaydin1@gmail.com" and CONTACT_EMAIL in text
    assert "github" not in text.replace("https://github.com/turgutaydin1/uygulama_guncellemeleri/releases", "").lower() and "pdfpratik.com" not in text and about.button.isVisible() == UPDATES_ON
    about.reject()
    assert ("Güncelleme" in " ".join(x.text() for x in SettingsDialog(win).findChildren(QLabel))) == UPDATES_ON


# ---------------------------------------------------------------- sekmeler ve sayfa gezme

def test_active_tab_is_orange(win, tmp_path):  # noqa: F811
    win.open_paths([make(tmp_path / "Bir.pdf"), make(tmp_path / "Iki.pdf")])
    wait(100)

    def color(i):
        r = win.tabs.tabRect(i)
        return win.tabs.grab().toImage().pixelColor(QPoint(r.left() + 9, r.center().y()) * win.devicePixelRatioF()).name()
    assert color(1) == "#ea580c" and color(0) == "#ffffff"
    win._show(win.views[0])
    wait(50)
    assert color(0) == "#ea580c" and color(1) == "#ffffff"
    win.show_home()
    wait(50)
    assert color(0) == "#ffffff"


def wheel(c, delta):
    vp = c.viewport()
    pos = QPointF(vp.rect().center())
    QApplication.sendEvent(vp, QWheelEvent(pos, vp.mapToGlobal(pos), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton, NONE,
                                           Qt.ScrollPhase.NoScrollPhase, False))


def test_page_by_page(win, tmp_path):  # noqa: F811
    d = pymupdf.open(make(tmp_path / "A.pdf", 5))
    d.new_page(3, width=842, height=595)  # farklı boyda sayfa
    d.save(tmp_path / "B.pdf")
    win.open_paths([str(tmp_path / "B.pdf")])
    wait(80)
    c, bar = win.view.reader.canvas, win.view.reader.view_bar
    assert not bar.previous.isEnabled()

    def whole(page):
        r = c._page_rect(page)
        return c.current_page() == page and r.top() >= 0 and r.bottom() <= c.viewport().height()
    for page in range(1, 6):
        wheel(c, -120)
        assert whole(page), page  # her tekerlek adımında tam bir sayfa
    wheel(c, -120)
    assert whole(5) and not bar.next.isEnabled()
    bar.previous.click()
    assert whole(4)
    QTest.keyClick(c, Qt.Key.Key_Left)
    assert whole(3)
    QTest.keyClick(c, Qt.Key.Key_PageDown)
    assert whole(4)
    for _ in range(3):
        wheel(c, 40)  # dokunmatik yüzey küçük adımlar gönderir
    assert whole(3)
    bar.width_button.click()  # genişliğe sığdırınca kesintisiz kayar
    at = c.verticalScrollBar().value()
    wheel(c, -120)
    assert 0 < c.verticalScrollBar().value() - at < c._sizes[3][1]


# ---------------------------------------------------------------- her yerde kapatma

TEAL = (0.08, 0.46, 0.56)


def icon(p, x, y, s=1.0, color=(0.05, 0.1, 0.3)):
    p.draw_circle((x + 10 * s, y + 10 * s), 10 * s, color=None, fill=color)
    p.draw_rect((x + 5 * s, y + 5 * s, x + 15 * s, y + 15 * s), color=(1, 1, 1), width=1.6 * s)
    p.draw_circle((x + 10 * s, y + 10 * s), 2.6 * s, color=(1, 1, 1), width=1.6 * s)


def footer_pdf(path, rotation=0):
    d = pymupdf.open()
    for n in range(4):
        p = d.new_page(width=600, height=600)
        p.draw_rect((0, 480, 600, 600), color=None, fill=TEAL)
        for i in range(12):
            p.insert_text((40, 60 + i * 20), f"{i + 1} Kitap adı oO {n} @ yazar", fontsize=13)
        icon(p, 480, 560)
        p.insert_text((510, 575), "/hesap", fontsize=12, color=(1, 1, 1))
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(480, 560, 500, 580), "uri": "https://ornek.com/a"})
        if n == 2:
            icon(p, 520, 100, 1.25)
            icon(p, 400, 300)
        p.set_rotation(rotation)
    d.save(path)
    return str(path)


def test_look_alikes_and_close(tmp_path):
    source = load_source(footer_pdf(tmp_path / "f.pdf"))
    same = areas.same_place(source, 0, (476, 556, 504, 584))
    assert [s.page for s in same] == [0, 1, 2, 3] and all(s.box == (476, 556, 504, 584) for s in same)
    found = areas.look_alikes(source, 0, (476, 556, 504, 584))
    assert sum(s.box[1] > 540 for s in found) == 4
    assert any(s.page == 2 and abs(s.box[0] - 398) < 4 for s in found)  # başka yerde
    assert any(s.page == 2 and abs(s.box[0] - 518) < 5 for s in found)  # başka yerde, daha büyük
    assert not any(s.sure and s.box[0] < 380 for s in found)  # yazılar simge sanılmaz
    with pytest.raises(areas.PlainArea):
        areas.look_alikes(source, 0, (300, 400, 340, 440))
    done = areas.close_areas(source, [areas.Spot(s.page, (476, 556, 560, 584)) for s in same], False)
    out = pymupdf.open(stream=done.data)
    for p in out:
        assert "hesap" not in p.get_text() and "Kitap" in p.get_text() and not p.get_links()
        pix = p.get_pixmap(clip=(478, 558, 556, 582))
        seen = {pix.pixel(x, y) for x in range(pix.width) for y in range(pix.height)}
        assert all(abs(c[0] - 20) < 8 and abs(c[2] - 143) < 8 for c in seen), seen  # iz ve çerçeve yok


@pytest.mark.parametrize("rotation", [0, 90])
def test_close_everywhere_ui(win, tmp_path, monkeypatch, rotation):  # noqa: F811
    win.open_paths([footer_pdf(tmp_path / "f.pdf", rotation)])
    win.view.document.rotate([win.view.document.pages[1].uid], 180 if not rotation else 90)
    win._pick_area()
    c = win.view.reader.canvas
    assert win.view.mode == "annotate" and c.tool == "area"
    uid = win.view.document.pages[0].uid
    box = QRectF(476, 556, 84, 28) if not rotation else QRectF(600 - 584, 476, 28, 84)
    c.area = (uid, box)
    c.area_changed.emit()
    menu = win.view.reader.area_menu
    assert menu.isVisible() and menu.every.isVisible()

    def run(dialog):
        dialog.show()
        assert dialog.list.count() == 4
        dialog.alike.setChecked(True)
        wait(50)
        assert dialog.list.count() >= 4
        dialog.grab().save(str(tmp_path.parent / f"heryer{rotation}.png"))
        dialog.only.setChecked(True)
        assert dialog.list.count() == 1
        dialog.same.setChecked(True)
        dialog.go.click()
        return dialog.result()
    monkeypatch.setattr(mw.AreaDialog, "exec", run)
    menu.every.click()
    assert win.view.document.title == "f_kapatilmis.pdf" and "4 sayfada 4 yer" in win.preview_bar.text.text()
    texts = [p.get_text() for p in win.view.document.base.doc]
    assert "hesap" not in texts[0] and "hesap" not in texts[2] and "Kitap" in texts[1]
    win.preview_bar.switch.click()
    assert "siyahla" in win.preview_bar.text.text() and len(win.views) == 2


def test_icon_cache_is_big_enough(win):  # noqa: F811
    """Simge belleği taşarsa her pencere ve tema değişimi yavaşlar."""
    from ui.icons import _pixmap
    from ui.theme import theme
    theme.set("dark")
    theme.set("light")
    before = _pixmap.cache_info().misses
    theme.set("dark")
    theme.set("light")
    assert _pixmap.cache_info().misses == before
