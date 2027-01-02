import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
pytest.importorskip("pdf2docx")
from core.exporter import export, resolve_target, to_number  # noqa: E402
from core.pdf_document import PdfDocument, PdfError, load_source  # noqa: E402

FONT = next((f for f in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
             if Path(f).exists()), None)
ROWS = [["Ürün", "Adet", "Fiyat", "Kod"], ["Çimento", "120", "1.234,50", "00123"],
        ["Şerit", "7", "-15,75", "12.05.2026"], ["=TOPLA(A1)", "0", "2.500,00", "10000000146"]]


def silent(*_):
    pass


def sample(path, **save):
    d = pymupdf.open()
    p = d.new_page()
    p.insert_font(fontname="F", fontfile=FONT)
    for i, text in enumerate(["Bu satır sonunda ışı", "İkinci satır burada baş", "şu sözle bitiyor."]):
        p.insert_text((60, 80 + i * 15), text, fontname="F", fontsize=11)
    for r in range(5):
        p.draw_line((60, 200 + r * 25), (500, 200 + r * 25))
    for c in range(5):
        p.draw_line((60 + c * 110, 200), (60 + c * 110, 300))
    for r, row in enumerate(ROWS):
        for c, text in enumerate(row):
            p.insert_text((66 + c * 110, 217 + r * 25), text, fontname="F", fontsize=10)
    d.new_page(width=842, height=595).insert_text((60, 60), "ikinci sayfa")
    d.save(path, **save)
    return PdfDocument(load_source(path, save.get("user_pw")), path=path)


def test_word_turkish_spacing_and_table(tmp_path):
    import docx
    doc = sample(tmp_path / "a.pdf")
    assert export(doc.pages, doc.base, tmp_path / "a.docx", "docx", silent) == ""
    out = docx.Document(tmp_path / "a.docx")
    text = " ".join(" ".join(p.text for p in out.paragraphs).split())
    assert "ışı İkinci" in text and "baş şu" in text and "ikinci sayfa" in text
    assert [c.text.strip() for c in out.tables[0].rows[1].cells] == ROWS[1]


def test_excel_values(tmp_path):
    import openpyxl
    d = pymupdf.open(sample(tmp_path / "ilk.pdf").path)
    d.delete_page(1)
    d.new_page().insert_text((60, 300), "ikinci sayfa", rotate=90)  # yan duran yazı
    d.save(tmp_path / "a.pdf")
    doc = PdfDocument(load_source(tmp_path / "a.pdf"))
    doc.rotate([doc.pages[1].uid])  # kullanıcı düzeltti
    export(doc.pages, doc.base, tmp_path / "a.xlsx", "xlsx", silent)
    book = openpyxl.load_workbook(tmp_path / "a.xlsx")
    assert book.sheetnames == ["Sayfa 1", "Sayfa 2"]
    rows = [list(r) for r in book["Sayfa 1"].iter_rows(values_only=True)]
    assert ["Çimento", 120, 1234.5, "00123"] in rows
    assert ["Şerit", 7, -15.75, "12.05.2026"] in rows
    assert ["=TOPLA(A1)", 0, 2500, "10000000146"] in rows
    cell = next(c for r in book["Sayfa 1"] for c in r if c.value == "=TOPLA(A1)")
    assert cell.data_type == "s"
    assert any("ışı" in str(r[0]) for r in rows)
    assert book["Sayfa 2"]["A1"].value == "ikinci sayfa"


def test_borderless_columns(tmp_path):
    import openpyxl
    d = pymupdf.open()
    p = d.new_page()
    for r, row in enumerate([("Ad", "Tutar"), ("Ali", "5"), ("Mehmet", "1200")]):
        p.insert_text((60, 80 + r * 16), row[0])
        p.insert_text((300 - pymupdf.get_text_length(row[1]), 80 + r * 16), row[1])
    d.save(tmp_path / "b.pdf")
    src = load_source(tmp_path / "b.pdf")
    export(src.refs(), src, tmp_path / "b.xlsx", "xlsx", silent)
    sheet = openpyxl.load_workbook(tmp_path / "b.xlsx").active
    assert [list(r) for r in sheet.iter_rows(values_only=True)] == [["Ad", "Tutar"], ["Ali", 5], ["Mehmet", 1200]]


def test_numbers():
    assert to_number("1.234", None) is None
    assert to_number("1.234", True) == 1234 and to_number("1.234", False) == 1.234
    assert to_number("10000000146", True) is None and to_number("0532", True) is None and to_number("12.05.2026", True) is None


def test_images(tmp_path):
    doc = sample(tmp_path / "a.pdf")
    doc.rotate([doc.pages[0].uid])
    for ext in ("jpg", "png"):
        export(doc.pages, doc.base, tmp_path / f"r.{ext}", ext, silent)
        one, two = (Image.open(tmp_path / f"r_0{n}.{ext}") for n in (1, 2))
        assert one.size == (3509, 2480) or abs(one.size[0] - 3508) < 3
        assert two.size[0] > two.size[1] and abs(one.info["dpi"][0] - 300) < 1
    export(doc.pages[:1], doc.base, tmp_path / "tek.png", "png", silent)
    assert (tmp_path / "tek.png").exists()


def test_scanned_and_encrypted(tmp_path):
    import docx
    Image.new("RGB", (600, 800), "gray").save(tmp_path / "s.png")
    src = load_source(tmp_path / "s.png")
    assert "taranmış" in export(src.refs(), src, tmp_path / "s.docx", "docx", silent)
    with pytest.raises(PdfError):
        export(src.refs(), src, tmp_path / "s.xlsx", "xlsx", silent)
    assert not (tmp_path / "s.xlsx").exists()
    doc = sample(tmp_path / "e.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="x")
    export(doc.pages, doc.base, tmp_path / "e.docx", "docx", silent)
    assert "ikinci sayfa" in " ".join(p.text for p in docx.Document(tmp_path / "e.docx").paragraphs)


def test_cancel_leaves_nothing(tmp_path):
    doc = sample(tmp_path / "a.pdf")

    def stop(done, total):
        raise InterruptedError
    for ext in ("docx", "xlsx", "jpg"):
        with pytest.raises(InterruptedError):
            export(doc.pages, doc.base, tmp_path / f"x.{ext}", ext, stop)
    assert [f.name for f in tmp_path.iterdir()] == ["a.pdf"]


@pytest.mark.parametrize("name,chosen,expected", [
    ("Rapor", "docx", "Rapor.docx"), ("Rapor.pdf", "docx", "Rapor.docx"), ("Rapor.docx", "pdf", "Rapor.docx"),
    ("Rapor v1.2", "pdf", "Rapor v1.2.pdf"), ("a.jpeg", "jpg", "a.jpeg"), ("a.jpg", "png", "a.png")])
def test_resolve(name, chosen, expected):
    path, fmt = resolve_target(name, chosen)
    assert path.name == expected and fmt == {".docx": "docx", ".pdf": "pdf", ".jpeg": "jpg", ".png": "png"}[path.suffix]


def test_word_keeps_designed_background(tmp_path):
    import docx
    d = pymupdf.open()
    p = d.new_page()
    p.draw_rect(p.rect, color=None, fill=(0.8, 0.9, 1))
    p.insert_font(fontname="F", fontfile=FONT)
    p.insert_text((60, 80), "Şık başlık", fontname="F", fontsize=24, color=(1, 0, 0))
    p2 = d.new_page(width=400, height=300)
    p2.insert_text((40, 60), "sade sayfa")
    d.save(tmp_path / "t.pdf")
    src = load_source(tmp_path / "t.pdf")
    export(src.refs(), src, tmp_path / "t.docx", "docx", silent)
    out = docx.Document(tmp_path / "t.docx")
    xml = out.element.xml
    assert "Şık başlık" in xml and "sade sayfa" in xml and 'behindDoc="1"' in xml and "FF0000" in xml
    assert [(round(s.page_width.pt), round(s.page_height.pt)) for s in out.sections] == [(595, 842), (400, 300)]
    image = next(r.target_part.blob for r in out.part.rels.values() if "image" in r.reltype)
    import io
    assert Image.open(io.BytesIO(image)).convert("RGB").getpixel((5, 5))[2] > 250
