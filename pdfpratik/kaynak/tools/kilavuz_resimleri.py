"""Kılavuz resimlerini programın kendisinden üretir: python tools/kilavuz_resimleri.py [en]

"en" yazılırsa İngilizce resimler assets/guide/en klasörüne konur; Türkçe dışındaki bütün diller onları gösterir.

Örnek belgeler burada uydurulur; hiçbir gerçek kişiye ait bilgi kullanılmaz.
"""
import io
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QT_SCALE_FACTOR"] = "2"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from PySide6.QtCore import QEventLoop, QPoint, QPointF, QRect, QRectF, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

from core import lang  # noqa: E402

DIL = sys.argv[1] if len(sys.argv) > 1 else "tr"
lang.use(DIL)
T_ = lang.T_
app = QApplication([])
app.setStyle("Fusion")

from core import bookmarks, editor_engine as ee, forms, recovery, scanner, settings, signatures  # noqa: E402

work = Path(tempfile.mkdtemp(prefix="pdfpratik_"))
settings._store = lambda: QSettings(str(work / "a.ini"), QSettings.Format.IniFormat)
settings.set_view_hides(False)  # resimlerde sayfa çubuğu hep görünsün
signatures.folder = lambda: work / "imzalar"
(work / "imzalar").mkdir()
(work / "kurtarma").mkdir()
recovery.folder = lambda: work / "kurtarma"
settings.set_tips(False)
settings.set_check_updates(False)

from ui import main_window as mw  # noqa: E402
from ui.area_dialog import AreaDialog  # noqa: E402
from ui.batch_dialog import BatchDialog  # noqa: E402
from ui.blank_dialog import BlankDialog  # noqa: E402
from ui.convert_dialog import ConvertDialog  # noqa: E402
from ui.split_dialog import SplitDialog  # noqa: E402
from ui.compress_panel import CompressPanel  # noqa: E402
from ui.home_page import GroupCard, RecentRow, WideCard  # noqa: E402
from ui.printing import PrintDialog  # noqa: E402
from ui.security_dialog import SecurityDialog  # noqa: E402
from ui.scan_dialog import ScanDialog  # noqa: E402
from ui.settings_dialog import SettingsDialog  # noqa: E402
from ui.stamp_dialog import StampDialog  # noqa: E402
from core.stamp import Stamp  # noqa: E402
from ui.replace_dialog import ReplaceDialog  # noqa: E402
from ui.seal_dialog import SealDialog  # noqa: E402
from ui.theme import theme  # noqa: E402

OUT = ROOT / "assets" / "guide" / ("" if DIL == "tr" else DIL)
FONT, BOLD = (str(ee.font_file(ee.font_families()[0], b, False)) for b in (False, True))
TEAL, ORANGE = (0.03, 0.57, 0.70), (0.92, 0.35, 0.05)


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(ready, ms=40000):
    for _ in range(ms // 50):
        if ready():
            break
        wait(50)
    wait(150)


def write(p, x, y, text, size=12.0, file=FONT, color=(0.1, 0.12, 0.18)):
    p.insert_text((x, y), text, fontsize=size, fontname="B" if file is BOLD else "R", fontfile=file, color=color)


def sample(path, new=False, pages=4):
    d = pymupdf.open()
    for n in range(pages):
        p = d.new_page()
        write(p, 60, 80, ("Bahçe Kulübü Bülteni", "Yaz Programı", "Üyelik Bilgileri", "Bütçe Tablosu")[n % 4], 24, BOLD)
        rows = ["Kulübümüz bu yıl on ikinci yaşını kutluyor.", "Fidan dikimi mart ayının ilk haftası başlıyor.",
                "Toplantılar her ayın son cumartesi günü yapılır.",
                "Yeni üyelerimiz tanışma kahvaltısına davetlidir.", "Sorularınızı dilek kutusuna bırakabilirsiniz."]
        for i in range(3 if n else 2):
            for k, row in enumerate(rows):
                if new and (n, i, k) == (0, 0, 2):
                    row = "Toplantılar her ayın ilk pazar günü yapılır."
                write(p, 60, 130 + i * 150 + k * 22, f"{n + 1}.{i * 5 + k + 1}  {row}")
        if new and n == 0:
            write(p, 60, 430, "Kütüphanemiz artık hafta sonu da açık.")
        if n == 2:
            for k, row in enumerate(("Örnek kayıt: Ayşe Örnek", "Telefon: 0532 000 00 00", "E-posta: ayse@ornek.com",
                                     "IBAN: TR00 0000 0000 0000 0000 0000 00")):
                write(p, 60, 600 + k * 22, row, 12, BOLD)
        p.draw_rect((0, 770, 595, 842), color=None, fill=TEAL)
        for k, x in enumerate((430, 455)):
            p.draw_circle((x, 806), 9, color=None, fill=(1, 1, 1))
            p.draw_circle((x, 806), 4, color=TEAL, width=2) if k else p.draw_rect((x - 4, 802, x + 4, 810), color=None, fill=TEAL)
        write(p, 472, 810, "/ornekkulup", 12, FONT, (1, 1, 1))
        if n == 1:
            p.draw_circle((520, 70), 18, color=None, fill=ORANGE if not new else TEAL)
    d.set_metadata({"author": "Örnek Yazar", "creator": "Örnek Program"})
    d.save(path)
    return str(path)


def photos(path):
    d = pymupdf.open()
    for n in range(3):
        sky = Image.linear_gradient("L").resize((1600, 1100))
        im = Image.composite(Image.new("RGB", sky.size, (255, 214, 170)), Image.new("RGB", sky.size, (70, 130, 190)), sky)
        dr = ImageDraw.Draw(im)
        for k in range(14):
            dr.ellipse((k * 120 - 40, 500 + (k % 3) * 90, k * 120 + 260, 1200), fill=(30 + k * 8, 110 + k * 6, 60 + n * 30))
        dr.ellipse((1200, 90, 1400, 290), fill=(250, 200, 70))
        im = Image.blend(im.filter(ImageFilter.GaussianBlur(2)), Image.effect_noise(im.size, 60).convert("RGB"), 0.08)
        b = io.BytesIO()
        im.save(b, "JPEG", quality=95)
        p = d.new_page()
        write(p, 60, 70, "Gezi Fotoğrafları", 22, BOLD)
        p.insert_image((60, 100, 535, 427), stream=b.getvalue())
        write(p, 60, 460, "Köy yolunda gün batımı.")
    d.save(path)
    return str(path)


def scanned(path):
    source = pymupdf.open(sample(work / "t0.pdf", pages=1))
    d = pymupdf.open()
    d.new_page().insert_image((0, 0, 595, 842), pixmap=source[0].get_pixmap(dpi=130))
    d.save(path)
    return str(path)


def rect_of(widget, root):
    return QRect(widget.mapTo(root, QPoint(0, 0)), widget.rect().size())


def save(name, root, marks=(), crop=None):
    """`marks`: bileşenler veya QRect'ler; sol üstlerine sırayla 1, 2, 3… konur."""
    wait(120)
    root = root.window() if isinstance(root, QWidget) else root
    picture = root.grab()
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont(app.font())
    font.setBold(True)
    font.setPixelSize(14)
    p.setFont(font)
    for n, mark in enumerate(marks, 1):
        r = QRectF(rect_of(mark, root) if isinstance(mark, QWidget) else mark)
        p.setPen(QColor("#EA580C"))
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = p.pen()
        pen.setWidthF(1.8)
        p.setPen(pen)
        p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 7, 7)
    for n, mark in enumerate(marks, 1):  # numaralar çerçevelerin altında kalmasın
        r = QRectF(rect_of(mark, root) if isinstance(mark, QWidget) else mark)
        center = QPointF(max(13, r.left() - 2), max(13, r.top() - 2))
        p.setPen(QColor("white"))
        p.setBrush(QColor("#EA580C"))
        p.drawEllipse(center, 11.5, 11.5)
        p.drawText(QRectF(center.x() - 12, center.y() - 12, 24, 24), Qt.AlignmentFlag.AlignCenter, str(n))
    p.end()
    if crop:
        k = picture.devicePixelRatio()
        picture = picture.copy(QRect(round(crop.x() * k), round(crop.y() * k), round(crop.width() * k), round(crop.height() * k)))
    picture.setDevicePixelRatio(1)
    path = OUT / f"{name}.png"
    picture.save(str(path))
    Image.open(path).convert("RGB").quantize(160, dither=Image.Dither.NONE).save(path, optimize=True)
    print(name, path.stat().st_size // 1024, "KB")


def span(*widgets, root):
    r = rect_of(widgets[0], root)
    for w in widgets[1:]:
        r = r.united(rect_of(w, root))
    return r


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    theme.apply("light")
    names = {k: work / v for k, v in dict(a="Bülten.pdf", b="Bülten yeni.pdf", f="Gezi.pdf", s="Tarama.pdf").items()}
    sample(names["a"])
    sample(names["b"], True)
    photos(names["f"])
    scanned(names["s"])
    w = mw.MainWindow()
    w.resize(2048, 860)
    w.show()
    for k in ("f", "b", "a"):
        settings.add_recent(names[k])
    w.show_home()
    wait(200)
    h = w.home
    cards, wide, recent = ([x for x in h.findChildren(kind) if not x.isHidden()] for kind in (GroupCard, WideCard, RecentRow))
    for row in recent:
        row.findChildren(QLabel)[-1].setText("C:\\Belgelerim")
    cards.remove(h.recent_card)
    save("basla", w, (h.drop_zone, h.recent_card, span(cards[0], cards[-1], root=w), span(*wide, root=w), w.help_button))

    w.open_paths([str(names["f"]), str(names["a"])])
    v = w.view
    wait(700)
    save("ekran", w, (w.tabs, span(w.big["file"], w.big["blank"], root=w), span(w.big["read"], w.big["annotate"], root=w), span(w.big["convert"], w.big["scan"], root=w),
                      v.reader.view_bar, span(w.undo_button, w.save_button, root=w), span(w.marks_button, w.theme_button, root=w)))
    bar = v.reader.view_bar
    v.reader.open_search()
    v.reader.search.edit.setText("üye")
    wait(900)
    save("oku", w, (span(bar.previous, root=w), bar.page, bar.zoom, bar.width_button, bar.page_button, v.reader.search))
    v.reader.close_search()
    c = v.reader.canvas
    uid = v.document.pages[0].uid
    boxes = c.text_of(uid)
    first, last = (boxes.text(0, len(boxes.chars) - 1).replace("\n", "").index(t) for t in ("1.2", "1.4"))
    c.text_range = (uid, first, last - 1)
    c.context_changed.emit()
    wait(200)
    shown = [c.mapper(uid).to_screen(b) for _, b in boxes.boxes(first, last - 1)]
    area = shown[0].united(shown[-1]).toAlignedRect()
    save("kopyala", w, (QRect(c.viewport().mapTo(w, area.topLeft()), area.size()), v.reader.selection_bar), QRect(0, 0, 2048, 620))
    c.clear_selection()

    w.resize(2048, 1080)
    w.set_mode("annotate")
    c, tools = v.reader.canvas, v.reader.toolbar.buttons
    uid = v.document.pages[0].uid
    c.add(uid, ee.TextEdit(390, 58, "Yeni yazı", size=24, color=rgb("#DC2626"), bold=True))
    c.picked = (uid, 0)
    c.context_changed.emit()
    wait(500)
    obj = v.reader.object_bar
    save("yazi", w, (tools["text"], tools["replace"], tools["deltext"], tools["image"], span(tools["erase"], tools["whiteout"], root=w), obj),
         QRect(0, 0, 2048, 760))
    w._undo()
    d = ReplaceDialog(w, v.document, "mart")
    d.new_edit.setText("nisan")
    d.show()
    save("degistir", d, (d.old_edit, d.new_edit, span(d.whole, d.case, root=d), d.list, d.go))
    d.reject()
    d = SealDialog(w, v.document)
    d.show()
    save("damga", d, (span(*d.ready.values(), root=d), d.edit, span(d.dated, d.colors, root=d), d.picker,
                      span(d.spots, d.sizes, root=d), d.preview, d.go))
    d.reject()
    text = c.text_of(uid)
    start = 27
    c.add(uid, ee.MarkupEdit("highlight", text.quads(start, start + 20), rgb("#FDE047")),
          ee.ShapeEdit("rect", ((52, 287), (420, 331)), rgb("#0891B2"), 2.0, None),
          ee.ShapeEdit("arrow", ((510, 400), (428, 322)), rgb("#EA580C"), 3.0, None), ee.NoteEdit(470, 130, "Bunu sor"))
    c.set_tool("rect")
    wait(500)
    save("isaret", w, (tools["select"], span(tools["highlight"], tools["squiggly"], root=w), span(tools["rect"], tools["ink"], root=w),
                       tools["note"], v.reader.toolbar.controls), QRect(0, 0, 2048, 1080))
    while v.document.can_undo:
        w._undo()
    w.resize(2048, 860)
    wait(300)
    c.set_tool("area")
    c.area = (uid, QRectF(415, 790, 145, 32))
    c.area_changed.emit()
    wait(400)
    menu = v.reader.area_menu
    buttons = menu.findChildren(mw.Button)
    save("alan", w, (tools["area"], *buttons[:3], span(menu.covers["blackout"], menu.covers["erase"], root=w), menu.every), QRect(0, 0, 2048, 860))
    source = mw.areas.plain_copy(v.document.pages, v.document.base)
    dialog = AreaDialog(w, source, 0, (415, 790, 560, 822))
    dialog.show()
    foot = span(dialog.blend, dialog.go, root=dialog)
    save("kapat", dialog, (dialog.same, dialog.alike, dialog.list, foot))
    dialog.reject()
    c.clear_selection()

    im = Image.new("RGB", (700, 300), "white")
    dr = ImageDraw.Draw(im)
    dr.line([(40, 200), (120, 70), (170, 220), (240, 110), (300, 200), (380, 140), (470, 190), (640, 150)], fill=(20, 40, 140),
            width=9, joint="curve")
    im.save(work / "imza.png")
    w._sign()
    v.reader.drawer.add_photo(work / "imza.png")
    drawer = v.reader.drawer
    c.place_image(signatures.saved()[0].read_bytes(), c.mapper(uid).to_screen(QPointF(400, 560)))
    wait(500)
    named = {b.text().strip(): b for b in drawer.findChildren(mw.Button)}
    cardw = [x for x in drawer.findChildren(QWidget) if x.accessibleName() == T_("Kayıtlı imza")]
    save("imza", w, (named[T_("İmza Çiz")], named[T_("Resimden Ekle")], cardw[0]),
         QRect(968, 0, 1080, 860))
    drawer.hide()
    while v.document.can_undo:
        w._undo()

    w.set_mode("merge")
    wait(700)
    desk = v.desk
    save("birlestir", w, (desk.add_button, cards_rect(desk, w)), QRect(0, 0, 2048, 640))
    d = SplitDialog(w, "Kitap", 12)
    d.step.setValue(4)
    d.show()
    save("bol", d, (d.single, d.every, d.typed, d.area, d.go))
    d.reject()
    w.set_mode("edit")
    desk.canvas.set_selection([v.document.pages[1].uid])
    wait(500)
    hover(desk, 0)
    save("sayfa", w, (hover_rect(desk, w), desk.bar, span(desk.all_button, desk.add_button, root=w)), QRect(0, 0, 2048, 860))
    desk.canvas.set_selection(())
    w.set_mode("read")

    d = ConvertDialog(w, "Bülten.pdf", 4, 0, "jpg")
    d.show()
    b = d.kind_buttons
    save("donustur", d, (b["docx"], b["xlsx"], span(b["jpg"], b["png"], d.quality, root=d), span(d.every, d.edit, root=d), d.go))
    d.reject()

    s = SecurityDialog(w, v.document, "encrypt")
    s.show()
    s.first.setText("Papatya-Tarla_72")
    s.second.setText("Papatya-Tarla_72")
    save("sifre", s, (s.first, s.owner, span(*s.allow.values(), root=s), s.encrypt_button))
    s.tabs["redact"].click()
    s.words.setPlainText("Ayşe Örnek")
    s.scan_button.click()
    wait(300)
    save("karart", s, (span(*s.kinds.values(), root=s), s.words, s.scan_button, s.list, span(s.black, s.blend, root=s), s.redact_button))
    s.tabs["clean"].click()
    save("temizlik", s, (list(s.traces.values())[0], s.clean_button))
    s.reject()
    scan = v.document
    result = mw.redactor.scan(scan.pages, scan.base, ["email", "phone", "iban"], ["Ayşe Örnek"])
    w._redact(scan, result, result.matches, False)
    wait(700)
    save("kaydet", w, (w.save_button, w.big["save-as"], w.preview_bar), QRect(0, 0, 2048, 760))
    w._discard()

    w.open_paths([str(names["s"])])
    until(lambda: not w.view.reader.banner.isHidden(), 4000)
    save("ocr", w, (w.big["ocr"], w.view.reader.banner,), QRect(0, 0, 2048, 620))
    w._close_current()

    w._show(next(x for x in w.views if x.document.title == "Gezi.pdf"))
    panel = CompressPanel(w, w.view.document, 0)
    panel.show()
    until(lambda: 50 in panel.results and len(panel.guesses) >= 3)
    save("sikistir", panel, (span(panel.left, panel.right, root=panel).adjusted(4, 4, -4, -4), span(*panel.cards, root=panel),
                             panel.slider, panel.explain, panel.go))
    panel.reject()
    pr = PrintDialog(w, w.view.document, 0)
    pr.printer_box.addItem("Ev Yazıcısı", "x")
    pr.printers = [1]
    pr.go.setEnabled(True)
    pr.note.setText("")
    pr.show()
    save("yazdir", pr, (pr.preview.geometry().adjusted(30, 16, -30, -10), span(pr.printer_box, pr.per_sheet, root=pr), pr.go))
    pr.reject()
    w._show(next(x for x in w.views if x.document.title == "Bülten.pdf"))
    w._compare()
    cv = w.compare
    cv.resize(1400, 760)
    cv.open_path(1, str(names["b"]))
    until(lambda: cv.result is not None)
    wait(600)
    save("karsilastir", cv, (cv.new_button, cv.swap_button, cv.modes["side"], cv.modes["overlay"], span(*cv.heads, root=cv), cv.tree, cv.report_button))
    cv.close()
    new_tools(w)
    settings.set_tips(True)
    st = SettingsDialog(w)
    st.area.setFixedHeight(st.inner.sizeHint().height())
    st.show()
    b = [x for x in st.findChildren(mw.Button)]
    st.shell_box.setEnabled(True)
    save("ayarlar", st, (span(b[1], b[2], root=st), st.menus_button, span(st.place_buttons[0], st.hide_box, root=st), st.clear_button, span(st.tips_box, st.tips_again, root=st),
                          span(st.recovery_box, st.resume_box, root=st), st.shell_box, span(st.guide_button, st.about_button, root=st)))
    st.reject()
    for x in w.views:
        x.document.mark_saved(x.document.path, x.document.pages)
    w.close()


def form_sample(path):
    d = pymupdf.open()
    p = d.new_page()
    write(p, 60, 80, "Üyelik Başvuru Formu", 24, BOLD)
    kinds = pymupdf
    rows = (("Ad Soyad", "ad", kinds.PDF_WIDGET_TYPE_TEXT, 24), ("Adres", "adres", kinds.PDF_WIDGET_TYPE_TEXT, 54),
            ("İl", "il", kinds.PDF_WIDGET_TYPE_COMBOBOX, 24), ("Bülten almak istiyorum", "bulten", kinds.PDF_WIDGET_TYPE_CHECKBOX, 16),
            ("Kuralları okudum", "kural", kinds.PDF_WIDGET_TYPE_CHECKBOX, 16))
    y = 130
    for label, name, kind, high in rows:
        write(p, 60, y + 15, label)
        f = pymupdf.Widget()
        f.field_type, f.field_name = kind, name
        f.rect = pymupdf.Rect(220, y, 236 if high == 16 else 500, y + high)
        f.border_color, f.fill_color = (0.5, 0.5, 0.5), (1, 1, 1)
        if kind == kinds.PDF_WIDGET_TYPE_COMBOBOX:
            f.choice_values, f.field_value = ["Ankara", "Bursa", "İzmir"], "Bursa"
        if name == "adres":
            f.field_flags = kinds.PDF_TX_FIELD_IS_MULTILINE
        p.add_widget(f)
        y += high + 16
    d.save(path)
    return str(path)


def new_tools(w):
    from ui.share import ShareDialog
    s = ShareDialog(w, ["C:/Belgelerim/Bülten.pdf"])
    s.show()
    save("paylas", s, tuple(s.row.buttons.values()))
    s.reject()
    w.open_paths([form_sample(work / "Başvuru.pdf")])
    v = w.view
    until(lambda: not v.reader.banner.isHidden(), 4000)
    c, layer = v.reader.canvas, v.reader.canvas.form
    ref = v.document.pages[0]
    by = {f.name: f for f in forms.fields_of(ref.source, 0)}
    for name, value in (("ad", "Ayşe Örnek"), ("bulten", "1")):
        layer._store(ref.uid, by[name], value)
    wait(500)

    def place(name):
        r = layer._rect(ref.uid, by[name]).toAlignedRect()
        return QRect(c.viewport().mapTo(w, r.topLeft()), r.size())
    save("form", w, (v.reader.banner, place("ad"), place("bulten"), place("il")), QRect(0, 0, 1300, 620))
    v.document.mark_saved(None, v.document.pages)
    w._close_current()

    w._show(next(x for x in w.views if x.document.title == "Bülten.pdf"))
    v = w.view
    d = StampDialog(w, v.document.pages, "Bülten")
    d.number.setChecked(True)
    d.lines.setChecked(True)
    d.top.setText("Bahçe Kulübü")
    d.low.setText("{tarih}")
    d.resize(1040, 960)
    d.show()
    until(lambda: not d.view.pixmap().isNull())
    wait(800)
    save("filigran", d, (d.mark, d.back_on, d.number, d.lines, d.view, d.go))
    d.reject()

    for page, title in ((0, "Bülten"), (1, "Yaz Programı"), (3, "Bütçe")):
        bookmarks.add(v.document, v.document.pages[page].uid, title)
    v.reader.show_bookmarks(True)
    panel = v.reader.panel
    panel.tree.setCurrentItem(panel.tree.topLevelItem(1))
    wait(500)
    save("yerimi", w, (w.marks_button, panel.add, panel.tree.geometry().adjusted(4, 4, -4, 0).translated(panel.mapTo(w, QPoint(0, 0))).intersected(
        QRect(0, 0, 2048, 330)), span(panel.rename, panel.remove, root=w)))
    v.reader.show_bookmarks(False)
    while v.document.can_undo:
        w._undo()

    folder = work / "Belgelerim"
    folder.mkdir()
    files = [sample(folder / f"{n}.pdf", pages=2) for n in ("Bülten", "Duyuru", "Rapor")]
    b = BatchDialog(w, files, "stamp")
    b.stamp = Stamp(text="KOPYA")
    b.stamp_note.setText("Eklenecek: “KOPYA”")
    b._sync()
    b.show()
    b.one.setChecked(True)
    save("toplu", b, (b.list, b.add_button, b.job, span(b.one, b.apart, root=b), b.go))
    b.close()

    scanner.devices = lambda: [scanner.Device("x", "Ev Tarayıcısı")]
    d = BlankDialog(w)
    d.styles["lines"].setChecked(True)
    d.show()
    save("bos", d, (span(d.size, d.turn, root=d), span(*d.styles.values(), root=d), d.back, d.count, d.preview, d.go))
    d.reject()
    s = ScanDialog(w, ("Bülten.pdf", 4, 0))
    s.find()
    s.resize(1120, 800)
    s.show()
    doc = pymupdf.open(str(work / "Bülten.pdf"))
    shots = [doc[n].get_pixmap(dpi=100) for n in range(3)]
    s.add([x.tobytes("png") for x in shots[:2]], 100)
    paper = Image.frombytes("RGB", (shots[2].width, shots[2].height), shots[2].samples)
    table = Image.new("RGB", (1500, 1700), (112, 84, 62))
    table.paste(paper.rotate(6, expand=True, fillcolor=(112, 84, 62)), (240, 160))
    table.save(work / "foto.jpg", quality=92)
    s.add_photos([str(work / "foto.jpg")])
    s.list.item(2).setSelected(True)
    s.note.setText("")
    save("tara", s, (span(s.device, s.quality, root=s), s.scan_button, s.photo_button, span(*s.fixes.values(), root=s),
                     span(s.fresh, s.read, root=s), span(s.enlarge, s.remove, root=s), s.list, s.go))
    s.done(0)


def rgb(color):
    c = QColor(color)
    return c.redF(), c.greenF(), c.blueF()


def cards_rect(desk, w):
    c = desk.canvas
    r = c.card_rect(0).united(c.card_rect(c.count - 1))
    at = c.viewport().mapTo(w, r.topLeft().toPoint())
    return QRect(at, r.size().toSize())


def hover(desk, i):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    c = desk.canvas
    r = c.card_rect(i)
    pos = QPointF(r.center())
    app.sendEvent(c.viewport(), QMouseEvent(QEvent.Type.MouseMove, pos, c.viewport().mapToGlobal(pos),
                                            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def hover_rect(desk, w):
    c = desk.canvas
    first, *_, last = c._button_rects(0)
    r = first.united(last)
    at = c.viewport().mapTo(w, QPoint(round(r.x()), round(r.y())))
    return QRect(at.x(), at.y(), round(r.width()), round(r.height()))


if __name__ == "__main__":
    main()
