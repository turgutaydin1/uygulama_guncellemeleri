"""Çizilmiş formu doldurulabilir yapma ve Geliştirmeyi Destekle penceresi."""
import io
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy
import pymupdf
import pytest
from PIL import Image
from PySide6.QtGui import QGuiApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import editor_engine as ee, form_maker, forms, settings, support, updater  # noqa: E402
from core.config import SUPPORT_URL  # noqa: E402
from core.pdf_document import Source, pdf_bytes  # noqa: E402
from tests.test_security_and_updater import manifest, net, publish  # noqa: E402,F401
from tests.test_ui import app, wait, win  # noqa: E402,F401
from ui import main_window as mw  # noqa: E402
from ui.support_dialog import SupportDialog  # noqa: E402
from ui.theme import theme  # noqa: E402


def drawn_form(turn=0, scan=False):
    d = pymupdf.open()
    p = d.new_page()
    font = ee.font_file("Arial", False, False)

    def put(x, y, t, size=11):
        p.insert_text((x, y), t, fontsize=size, fontname="R", fontfile=font)
    put(60, 60, "DOĞUM VE ODA BİLGİLERİ OKUL 0 O D Q", 14)
    put(60, 80, "Bu yazı kutu değildir, altında da çizgi vardır.")
    p.draw_line((60, 84), (300, 84))
    for n, t in enumerate(("Adı Soyadı", "Doğum Yeri", "Telefon")):
        y = 110 + 28 * n
        p.draw_rect((60, y, 200, y + 28))
        p.draw_rect((200, y, 480, y + 28))
        put(66, y + 18, t)
    p.draw_rect((60, 210, 480, 238))
    put(66, 228, "Adresi:")
    for n, t in enumerate(("Evet", "Hayır")):
        put(66, 268 + 18 * n, t)
        p.draw_rect((110, 260 + 18 * n, 119, 269 + 18 * n))
    put(66, 330, "İmza: ..............................")
    p.draw_line((300, 332), (440, 332))
    p.draw_rect((60, 360, 480, 460))
    if turn:  # içi yan duran ama /Rotate ile düz görünen sayfa
        side = pymupdf.open()
        q = side.new_page(width=p.rect.height, height=p.rect.width)
        q.show_pdf_page(q.rect, d, 0, rotate=90)
        q.set_rotation(turn)
        d = side
    if scan:
        pix = p.get_pixmap(dpi=200)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(0.25, fillcolor="white", resample=Image.BICUBIC)
        a = numpy.asarray(im).astype(float) * 0.9 + 15 + numpy.random.default_rng(1).normal(0, 5, (im.height, im.width, 3))
        b = io.BytesIO()
        Image.fromarray(a.clip(0, 255).astype("uint8")).save(b, "JPEG", quality=80)
        d = pymupdf.open()
        q = d.new_page()
        q.insert_image(q.rect, stream=b.getvalue())
    return d.tobytes()


def test_finds_every_blank():
    source = Source(drawn_form(), "f.pdf")
    data, texts, checks = form_maker.make(source.refs(), source)
    fields = forms.fields_of(Source(data, "g.pdf"), 0)
    assert (texts, checks) == (7, 2) and len(fields) == 9 and len({f.name for f in fields}) == 9
    kinds = [f.kind for f in fields]
    assert kinds == ["text"] * 4 + ["check"] * 2 + ["text"] * 3
    assert fields[0].box[0] > 199 and fields[3].box[0] > 100  # "Adresi:" yazısının sağından başlar
    assert fields[-1].multiline and not fields[0].multiline


def test_scan_and_rotation():
    source = Source(drawn_form(scan=True), "f.pdf")
    _, texts, checks = form_maker.make(source.refs(), source)
    assert checks == 2 and texts >= 5
    results = {}
    for turn in (90, 270):  # biri düz, öteki baş aşağı görünür
        source = Source(drawn_form(turn), "f.pdf")
        data, texts, checks = form_maker.make(source.refs(), source)
        results[turn] = Source(data, "g.pdf"), texts, checks
    made, texts, checks = max(results.values(), key=lambda r: r[1])
    assert (texts, checks) == (7, 2)
    ref = made.refs()[0]
    first = forms.fields_of(made, 0)[0]
    assert first.box[0] > 199 and first.box[2] - first.box[0] > 200
    edits = forms.changes([ref], ref, first, "Ayşe")[ref.uid]
    out = pymupdf.open(stream=pdf_bytes([replace(ref, edits=edits, look=10 ** 9 + 77)], made))
    word = next(w for w in out[0].get_text("words") if w[4] == "Ayşe")
    box = pymupdf.Rect(word[:4]) * out[0].rotation_matrix
    assert box.width > box.height and box in pymupdf.Rect(first.box) + (-2, -2, 2, 2)  # yazı düz durur


def test_nothing_to_fill():
    d = pymupdf.open()
    d.new_page().insert_text((60, 60), "Yalnızca yazı OOO DDD 000")
    source = Source(d.tobytes(), "f.pdf")
    assert form_maker.make(source.refs(), source) == (b"", 0, 0)


def test_fill_through_window(win, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "Form.pdf"
    path.write_bytes(drawn_form())
    before = path.read_bytes()
    win.open_paths([str(path)])
    answers = [None, True]
    monkeypatch.setattr(mw, "ask", lambda *a, **k: answers.pop(0))
    win._fill_form()
    assert len(win.views) == 1  # vazgeçince hiçbir şey olmaz
    win._fill_form()
    view = win.view
    assert len(win.views) == 2 and view.document.preview and "7 yazı" in win.preview_bar.text.text()
    assert not view.reader.banner.isHidden()
    ref = view.document.pages[0]
    fields = forms.fields_of(ref.source, 0)
    edits = forms.changes(view.document.pages, ref, fields[0], "Ayşe Işık Güğüm")
    view.document.set_many_edits(edits)
    view.document.set_many_edits(forms.changes(view.document.pages, view.document.pages[0],
                                               next(f for f in fields if f.kind == "check"), "1"))
    out = pymupdf.open(stream=pdf_bytes(view.document.pages, view.document.base))
    values = [w.field_value for w in out[0].widgets()]
    assert "Ayşe Işık Güğüm" in values and "Ayşe Işık Güğüm" in out[0].get_text() and values.count("Yes") == 1
    x = out[0].get_pixmap(dpi=144, clip=(111, 261, 118, 268))
    assert min(x.samples) < 100  # onay işareti görünür
    assert path.read_bytes() == before


# ---------------------------------------------------------------- destek penceresi

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_support_window(win, monkeypatch, mode):  # noqa: F811
    import cv2
    from ui import support_dialog
    theme.apply(mode)
    opened = []
    monkeypatch.setattr(support_dialog.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    d = SupportDialog(win)
    d.show()
    wait(50)
    shot = d.grab().toImage().convertToFormat(d.grab().toImage().Format.Format_RGB888)
    a = numpy.frombuffer(shot.constBits(), numpy.uint8).reshape(shot.height(), shot.bytesPerLine())[:, :shot.width() * 3]
    text, *_ = cv2.QRCodeDetector().detectAndDecode(a.reshape(shot.height(), shot.width(), 3)[:, :, ::-1].copy())
    assert text == SUPPORT_URL and d.code.width() >= 220  # pencerenin görüntüsünden okunuyor
    d.open.click()
    assert opened == [SUPPORT_URL]
    d.copy.click()
    assert QGuiApplication.clipboard().text() == SUPPORT_URL and "Kopyalandı ✓" in d.copy.text()
    wait(2150)
    assert "Linki Kopyala" in d.copy.text()
    d.reject()
    theme.apply("light")


def test_support_only_on_click(win, monkeypatch):  # noqa: F811
    """Destek yerleri yalnızca tıklayınca açılır; SUPPORT_ON kapalıyken hiç görünmez."""
    from core.config import SUPPORT_ON
    from ui import about_dialog
    shown = []
    monkeypatch.setattr(SupportDialog, "exec", lambda self: shown.append(1))
    wait(100)
    assert not shown  # açılışta kendiliğinden çıkmaz
    assert "PDFPratik ücretsizdir" in win.home.support.text()
    win.home.show()
    wait(20)
    about = about_dialog.AboutDialog(win)
    about.show()
    wait(20)
    assert win.home.support.isVisible() == SUPPORT_ON and about.support.isVisible() == SUPPORT_ON
    win.home.support.linkActivated.emit("destek")
    about.support.click()
    assert shown == [1, 1]  # düğmeler hazır: SUPPORT_ON açılınca çalışır
    about.reject()


def test_support_address(net):  # noqa: F811
    for bad in ("http://buymeacoffee.com/a", "https://evil.com/a", "https://buymeacoffee.com.evil.com/a", "https://x@github.com/a",
                "https://github.com", "", None, 5, "https://[a"):
        assert not support.valid(bad), bad

    def with_support(url):
        root = json.loads(manifest())
        root["support_url"] = url
        data = json.dumps(root).encode()
        publish(net, data)
        updater.UpdateCheck().run()
    assert support.address() == SUPPORT_URL
    with_support("https://github.com/sponsors/ornek")
    assert support.address() == "https://github.com/sponsors/ornek"
    with_support("https://evil.com/a")
    assert support.address() == SUPPORT_URL
    settings.set_support_url("https://evil.com/a")  # ayar elle değiştirilse de geçmez
    assert support.address() == SUPPORT_URL
