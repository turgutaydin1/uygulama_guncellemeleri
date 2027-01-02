"""Microsoft Store icin ekran goruntuleri: programin kendisinden, uydurma belgelerle.

    python tools/ekran_goruntusu.py [en]

Ciktilar: kurulum/magaza/ekran_goruntuleri/<dil>/*.png (3072x1728)
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QT_SCALE_FACTOR"] = "1.5"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PySide6.QtCore import QEventLoop, QRectF, QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core import lang  # noqa: E402

DIL = sys.argv[1] if len(sys.argv) > 1 else "tr"
lang.use(DIL)
EN = DIL != "tr"
app = QApplication([])
app.setStyle("Fusion")

from core import editor_engine as ee, forms, recovery, settings  # noqa: E402

work = Path(tempfile.mkdtemp(prefix="pdfpratik_"))
settings._store = lambda: QSettings(str(work / "a.ini"), QSettings.Format.IniFormat)
recovery.folder = lambda: work
settings.set_view_hides(False)
settings.set_tips(False)
settings.set_check_updates(False)
settings.recent_files = lambda: []

from ui import main_window as mw  # noqa: E402
from ui.theme import theme  # noqa: E402

OUT = ROOT / "kurulum" / "magaza" / "ekran_goruntuleri" / DIL
FONT, BOLD = (str(ee.font_file(ee.font_families()[0], b, False)) for b in (False, True))
TEAL, GRAY = (0.03, 0.57, 0.70), (0.55, 0.6, 0.65)


def say(tr, en):
    return en if EN else tr


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def write(p, x, y, text, size=12.0, bold=False, color=(0.1, 0.12, 0.18)):
    p.insert_text((x, y), text, fontsize=size, fontname="B" if bold else "R", fontfile=BOLD if bold else FONT, color=color)


def report():
    d = pymupdf.open()
    titles = say(("Bahçe Kulübü Bülteni", "Yaz Programı", "Üyelik Bilgileri", "Bütçe", "Etkinlikler", "Gönüllüler", "Atölyeler", "Kapanış"),
                 ("Garden Club Bulletin", "Summer Programme", "Membership", "Budget", "Events", "Volunteers", "Workshops", "Closing"))
    rows = say(("Kulübümüz bu yıl on ikinci yaşını kutluyor.", "Fidan dikimi mart ayının ilk haftası başlıyor.",
                "Toplantılar her ayın son cumartesi günü yapılır.", "Yeni üyelerimiz tanışma kahvaltısına davetlidir.",
                "Sorularınızı dilek kutusuna bırakabilirsiniz."),
               ("Our club celebrates its twelfth year this spring.", "Tree planting starts in the first week of March.",
                "Meetings are held on the last Saturday of each month.", "New members are invited to the welcome breakfast.",
                "You can leave your questions in the suggestion box."))
    for n, title in enumerate(titles):
        p = d.new_page()
        p.draw_rect((0, 0, 595, 120), color=None, fill=TEAL)
        write(p, 60, 72, title, 26, True, (1, 1, 1))
        for i in range(3):
            write(p, 60, 170 + i * 190, say(f"Bölüm {n + 1}.{i + 1}", f"Section {n + 1}.{i + 1}"), 15, True)
            for k, row in enumerate(rows):
                write(p, 60, 198 + i * 190 + k * 22, row)
        write(p, 275, 812, f"{n + 1} / {len(titles)}", 10, color=GRAY)
    path = work / say("Bülten.pdf", "Bulletin.pdf")
    d.save(path)
    return str(path)


def form():
    d = pymupdf.open()
    p = d.new_page()
    write(p, 60, 90, say("Üyelik Başvuru Formu", "Membership Application"), 24, True)
    names = say(("Adı Soyadı", "Adresi", "Telefonu", "E-posta"), ("Full name", "Address", "Phone", "E-mail"))
    for i, name in enumerate(names):
        y = 130 + i * 34
        p.draw_rect((60, y, 180, y + 34), color=(0.2, 0.2, 0.2), width=0.8)
        p.draw_rect((180, y, 535, y + 34), color=(0.2, 0.2, 0.2), width=0.8)
        write(p, 68, y + 21, name)
        w = pymupdf.Widget()
        w.field_name, w.field_type, w.border_width = name, pymupdf.PDF_WIDGET_TYPE_TEXT, 0
        w.rect, w.text_font, w.text_fontsize = pymupdf.Rect(182, y + 1, 533, y + 33), "Helv", 0
        p.add_widget(w)
    write(p, 60, 310, say("İlgi alanlarınız", "Your interests"), 13, True)
    for i, name in enumerate(say(("Sebze bahçesi", "Meyve ağaçları", "Çiçekler"), ("Vegetables", "Fruit trees", "Flowers"))):
        w = pymupdf.Widget()
        w.field_name, w.field_type, w.field_value = name, pymupdf.PDF_WIDGET_TYPE_CHECKBOX, False
        w.rect, w.border_color = pymupdf.Rect(62, 326 + i * 26, 76, 340 + i * 26), (0.2, 0.2, 0.2)
        p.add_widget(w)
        write(p, 86, 338 + i * 26, name)
    path = work / say("Başvuru.pdf", "Application.pdf")
    d.save(path)
    return str(path)


def snap(name):
    wait(900)
    win.grab().save(str(OUT / name))
    print(" ", name)


OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
theme.apply("light")
win = mw.MainWindow()
win.resize(2048, 1152)
win.show()
win.open_paths([report()])
view = win.view
snap("01_oku.png")
win.set_mode("edit")
c = view.desk.canvas
uids = [p.uid for p in view.document.pages]
c.set_selection(uids[1:4])
snap("02_sayfa_duzenle.png")
win.set_mode("annotate")
c = view.reader.canvas
c.set_tool("area")
c.area = (uids[0], QRectF(52, 360, 330, 130))
c.area_changed.emit()
snap("03_duzenle_isaretle.png")
win.set_mode("read")
win.open_paths([form()])
wait(600)
c, layer = win.view.reader.canvas, win.view.reader.canvas.form
ref = win.view.document.pages[0]
fields = forms.fields_of(ref.source, 0)
for f, value in zip(fields, (say("Ayşe Örnek", "Jane Sample"), say("Örnek Mahallesi, Uzun Çınar Sokak No: 12 Daire 5, Çankaya / Ankara, parkın karşısı",
                                                                     "12 Long Plane Tree Street, Flat 5, Sample Quarter, Springfield, opposite the park"), "000 000 00 00")):
    layer._store(ref.uid, f, value)
for f in [f for f in fields if f.kind == "check"][::2]:
    layer._store(ref.uid, f, "1")
wait(300)
layer.open(ref.uid, fields[1])
layer.editor.moveCursor(layer.editor.textCursor().MoveOperation.End)
snap("04_form_doldur.png")
win.view.reader.flush()
win.show_home()
snap("05_ana_sayfa.png")
theme.apply("dark")
win._show(view)
snap("06_karanlik.png")
os._exit(0)
