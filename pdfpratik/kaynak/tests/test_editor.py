import sys
from dataclasses import replace
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtCore import QPointF, QRectF

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import editor_engine as ee  # noqa: E402
from core.pdf_document import PdfDocument, build_pdf_bytes, load_source, write_pdf  # noqa: E402
from core.renderer import render  # noqa: E402

RED, TEAL = (1.0, 0.0, 0.0), (0.03, 0.57, 0.7)


def make(path, rotate=0, crop=False, origin=(0, 0)):
    d = pymupdf.open()
    p = d.new_page(width=400, height=600)
    p.draw_rect((0, 0, 400, 60), color=(0.9, 0.9, 0.5), fill=(0.9, 0.9, 0.5))
    p.insert_text((50, 40), "Baslik burada", fontsize=14)
    for i in range(6):
        p.insert_text((50, 100 + i * 10), f"satir{i} kelime uzun metin", fontsize=10)
    p.add_text_annot((300, 300), "eski not")
    if origin != (0, 0):
        x, y = origin
        d.xref_set_key(p.xref, "MediaBox", f"[{x} {y} {x + 380} {y + 560}]")
    if crop:
        d.xref_set_key(p.xref, "CropBox", "[30 40 390 590]")
    p.set_rotation(rotate)
    d.save(path)
    return str(path)


CASES = [dict(), dict(rotate=90), dict(rotate=180), dict(rotate=270), dict(rotate=90, crop=True),
         dict(crop=True), dict(rotate=270, origin=(10, 20))]


@pytest.fixture(params=CASES, ids=str)
def doc(request, tmp_path):
    path = make(tmp_path / "a.pdf", **request.param)
    return PdfDocument(load_source(path), path=path)


def edit(doc, *items):
    ref = doc.pages[0]
    doc.set_edits(ref.uid, ref.edits + items)
    return doc.pages[0]


def saved(doc, tmp_path):
    out = tmp_path / "out.pdf"
    write_pdf(doc.pages, doc.base, out)
    return pymupdf.open(out)


def find(ref, text):
    t = ee.PageText(ref)
    joined = "".join(c.c for c in t.chars)
    a = joined.index(text)
    return t, a, a + len(text) - 1


def colored_box(ref, test):
    """Görünümde `test(r,g,b)` sağlayan piksellerin N koordinatlarındaki çerçevesi (ek dönüşsüz)."""
    view, index = ref.view
    w = round(ref.base_size[0] * 2)
    img = render(view, index, w)
    raw = bytes(img.constBits())
    pts = [(x, y) for y in range(img.height()) for x in range(img.width())
           if test(*raw[(i := y * img.bytesPerLine() + 3 * x):i + 3])]
    assert pts, "renk bulunamadı"
    ox, oy = ref.crop[:2] if ref.crop else (0, 0)
    xs, ys = [p[0] / 2 for p in pts], [p[1] / 2 for p in pts]
    return QRectF(min(xs) + ox, min(ys) + oy, max(xs) - min(xs), max(ys) - min(ys))


def is_red(r, g, b):
    return r > 180 and g < 90 and b < 90


def near(a, b, tol=2.5):
    return all(abs(x - y) <= tol for x, y in zip(a.getCoords(), b.getCoords()))


def test_delete_text_only_that_line(doc, tmp_path):
    t, a, b = find(doc.pages[0], "satir2")
    ref = edit(doc, ee.RedactEdit(t.erase_boxes(a, b)))
    for text in (ref.view[0].doc[0].get_text(), saved(doc, tmp_path)[0].get_text()):
        assert "satir2" not in text
        assert all(f"satir{i}" in text for i in (0, 1, 3, 4, 5)) and text.count("kelime") == 6
    raw = (tmp_path / "out.pdf").read_bytes()
    assert b"satir2" not in raw


def test_erase_area_matches_background(doc, tmp_path):
    t, a, b = find(doc.pages[0], "Baslik burada")
    r = t.boxes(a, b)[0][1].adjusted(-2, -2, 2, 2)
    box = r.getCoords()
    fill = ee.sample_background(doc.pages[0], box)
    assert max(abs(x - y) for x, y in zip(fill, (0.9, 0.9, 0.5))) < 0.03
    edit(doc, ee.RedactEdit((box,), fill))
    out = saved(doc, tmp_path)
    assert "Baslik" not in out[0].get_text() and "satir0" in out[0].get_text()


def test_text_position_font_turkish(doc, tmp_path):
    text = "ğüşıİöç ĞÜŞÖÇ"
    e = ee.TextEdit(120, 250, text, "Arial", 20, RED, bold=True)
    ref = edit(doc, e)
    box, ink = ee.bounds(e), colored_box(ref, is_red)
    assert box.adjusted(-2, -2, 2, 2).contains(ink) and ink.width() > box.width() * 0.9
    out = saved(doc, tmp_path)
    assert text in out[0].get_text()
    fonts = [f for f in out[0].get_fonts() if f[2] == "Type0"]
    assert fonts and all(out.extract_font(f[0])[3] for f in fonts)
    assert (tmp_path / "out.pdf").stat().st_size < 60_000  # yazı tipi küçültülmüş


def test_text_upright_after_user_rotation(doc):
    doc.rotate([doc.pages[0].uid])
    ref = doc.pages[0]
    m = ee.Mapper(ref, 1)
    p = m.to_page(QPointF(60, 80))
    e = ee.TextEdit(p.x(), p.y(), "UZUN YAZI", size=20, color=RED, angle=ref.rotation)
    ref = edit(doc, e)
    ink = ee.Mapper(ref, 1).to_screen(colored_box(ref, is_red))
    assert ink.width() > 3 * ink.height() and abs(ink.left() - 60) < 4 and 80 <= ink.top() < 92


def test_markup_kinds(doc, tmp_path):
    t, a, b = find(doc.pages[0], "satir1 kelime")
    for kind in ("highlight", "underline", "strikeout", "squiggly"):
        edit(doc, ee.MarkupEdit(kind, t.quads(a, b), RED))
    out = saved(doc, tmp_path)[0]
    kinds = {x.type[1]: x for x in out.annots()}
    assert {"Highlight", "Underline", "StrikeOut", "Squiggly"} <= set(kinds)
    want = t.boxes(a, b)[0][1]
    got = kinds["Highlight"].rect * out.rotation_matrix
    got.normalize()
    assert near(QRectF(QPointF(*got.tl), QPointF(*got.br)), want, 5)
    doc.undo(), doc.undo(), doc.undo()
    doc.redo()  # altı çizili
    ref = doc.pages[0]
    pure = replace(ref, edits=ref.edits[1:], look=-ref.look)
    ink = colored_box(pure, is_red).center()
    ul, ur, ll, lr = t.quads(a, b)[0]  # çizgi, yazının okunduğu yöne göre altta olmalı
    top, bottom = ((ul[0] + ur[0]) / 2, (ul[1] + ur[1]) / 2), ((ll[0] + lr[0]) / 2, (ll[1] + lr[1]) / 2)
    here = (ink.x(), ink.y())
    assert ee.math.dist(here, bottom) < ee.math.dist(here, top)


@pytest.mark.parametrize("kind", ["rect", "ellipse", "line", "arrow", "ink"])
def test_shapes(doc, kind, tmp_path):
    pts = ((100, 200), (180, 260)) if kind != "ink" else ((100, 200), (120, 260), (150, 210), (180, 260))
    ref = edit(doc, ee.ShapeEdit(kind, pts, RED, 2, TEAL if kind in ("rect", "ellipse") else None))
    ink = colored_box(ref, is_red)
    assert near(ink, QRectF(100, 200, 80, 60), 9 if kind in ("ink", "arrow") else 2.5)
    moved = ee.moved(ref.edits[0], 20, 10)
    assert near(ee.bounds(moved), QRectF(120, 210, 80, 60), 0.01)
    assert near(ee.bounds(ee.resized(moved, QRectF(10, 20, 30, 40))), QRectF(10, 20, 30, 40), 0.01)
    assert len(saved(doc, tmp_path)[0].get_drawings()) >= 2


def test_notes(doc, tmp_path):
    ref = edit(doc, ee.NoteEdit(150, 350, "yeni şğı notu"))
    old, new = ee.notes_of(ref)
    assert (old.existing, old.text, new.edit, new.text) == (0, "eski not", 0, "yeni şğı notu")
    assert new.box.intersects(QRectF(130, 330, 40, 40))
    edit(doc, ee.NoteChange(0, "değişti"))
    assert {a.info["content"] for a in saved(doc, tmp_path)[0].annots()} == {"değişti", "yeni şğı notu"}
    ref = doc.pages[0]
    doc.set_edits(ref.uid, (ref.edits[0], ee.NoteChange(0, None)))
    assert [n.text for n in ee.notes_of(doc.pages[0])] == ["yeni şğı notu"]


def test_crop_then_edit(doc, tmp_path):
    ref = doc.pages[0]
    t, a, b = find(ref, "satir3 kelime")
    r = t.boxes(a, b)[0][1]
    box = r.adjusted(-6, -4, 40, 40).intersected(QRectF(0, 0, *ref.base_size))
    doc.set_crops({ref.uid: box.getCoords()})
    ref = doc.pages[0]
    assert ref.view[0].sizes[0] == pytest.approx(ref.base_size, abs=0.1)
    t2, a2, b2 = find(ref, "satir3 kelime")
    assert near(t2.boxes(a2, b2)[0][1], r, 0.5)
    ref = edit(doc, ee.ShapeEdit("rect", ((r.left(), r.top()), (r.right(), r.bottom())), RED, 1))
    assert near(colored_box(ref, is_red), r, 2)
    out = saved(doc, tmp_path)[0]
    assert (out.rect.width, out.rect.height) == pytest.approx(ref.base_size, abs=0.1)
    flat = pymupdf.open(stream=build_pdf_bytes(doc.pages, doc.base))[0]
    assert "satir3" in flat.get_text() and "Baslik" not in flat.get_text()
    word = next(w for w in flat.get_text("words") if w[4].startswith("satir3"))
    first = t.boxes(a, a + 5)[0][1]
    assert abs(word[0] - (first.left() - box.left())) < 1.5


def test_region_removes_outside(doc, tmp_path):
    ref = doc.pages[0]
    t, a, b = find(ref, "satir3 kelime uzun metin")
    r = t.boxes(a, b)[0][1]
    box = r.adjusted(-6, 2.5, 6, -2.5)
    src = ee.region_source(ref, box.adjusted(0, -2.4, 0, 2.4).getCoords())
    text = src.doc[0].get_text()
    assert "satir3" in text
    (tmp_path / "r.pdf").write_bytes(src.data)
    d = pymupdf.open(tmp_path / "r.pdf")
    for key in ("MediaBox", "CropBox"):
        d.xref_set_key(d[0].xref, key, "[-900 -900 1500 1500]")
    whole = d.reload_page(d[0])
    assert "Baslik" not in whole.get_text() and "satir0" not in whole.get_text()
    assert src.sizes[0] == pytest.approx((box.width(), box.height() + 4.8), abs=0.2)


def test_undo_redo_and_mapper(doc):
    start = doc.pages
    edit(doc, ee.NoteEdit(10, 10, "x"))
    after = doc.pages
    doc.undo()
    assert doc.pages is start and not doc.dirty and doc.can_redo
    doc.redo()
    assert doc.pages is after and not doc.can_redo
    for _ in range(4):
        doc.rotate([doc.pages[0].uid])
        ref = doc.pages[0]
        m = ee.Mapper(ref, 1.7, 30, 40)
        p = m.to_page(m.to_screen(QPointF(33, 77)))
        assert abs(p.x() - 33) < 1e-6 and abs(p.y() - 77) < 1e-6
        whole = m.to_screen(QRectF(0, 0, *ref.base_size))
        assert near(whole, QRectF(30, 40, ref.size[0] * 1.7, ref.size[1] * 1.7), 0.001)


def test_wrap_and_align():
    e = ee.TextEdit(0, 0, "bir iki üç dört beş altı", size=12, width=60, align="right")
    rows, w, h = e.layout()
    assert len(rows) > 2 and w == 60 and rows[0][0] > 0
    assert ee.closest_family("ABCDEF+ArialMT") == "Arial"


def test_erase_keeps_patterned_background(tmp_path):
    from PIL import Image, ImageChops, ImageDraw, ImageFont
    base = Image.merge("RGB", [Image.linear_gradient("L").resize((800, 800)).point(lambda v, k=k: 90 + v // 3 + k)
                               for k in (0, 30, 60)])
    drawn = base.copy()
    font = next((f for f in ("C:/Windows/Fonts/arial.ttf",
                             "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf") if Path(f).exists()), None)
    ImageDraw.Draw(drawn).text((200, 360), "TARANMIS YAZI", fill=(20, 20, 20), font=ImageFont.truetype(font, 40))
    drawn.save(tmp_path / "z.png")
    d = pymupdf.open()
    p = d.new_page(width=400, height=400)
    p.insert_image(p.rect, filename=tmp_path / "z.png")
    p.insert_text((100, 100), "gercek yazi", fontsize=20)
    d.save(tmp_path / "z.pdf")
    ref = load_source(tmp_path / "z.pdf").refs()[0]
    doc = PdfDocument(ref.source, [ref])
    doc.set_edits(ref.uid, [ee.erase_area(ref, (90, 80, 260, 110)), ee.erase_area(ref, (90, 170, 290, 210))])
    img = render(*doc.pages[0].view, 800)
    shot = Image.frombytes("RGB", (800, 800), bytes(img.constBits()), "raw", "RGB", img.bytesPerLine())
    assert max(hi for _, hi in ImageChops.difference(shot, base).getextrema()) < 14
    assert "gercek" not in doc.pages[0].view[0].doc[0].get_text()
