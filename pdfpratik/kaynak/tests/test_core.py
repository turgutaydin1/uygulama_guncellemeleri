import io
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.pdf_document import (PasswordRequired, PdfDocument, PdfError, load_source,  # noqa: E402
                               split_pages, unique_path, write_pdf)
from core.search import find_on_page  # noqa: E402


def make(path, n=5, tag="A", toc=False, **kw):
    d = pymupdf.open()
    for i in range(n):
        d.new_page().insert_text((50, 60), f"{tag}{i + 1}")
    if toc:
        d.set_toc([[1, f"{tag}-bolum{i + 1}", i + 1] for i in range(n)])
    d.save(path, **kw)
    return path


def texts(path, pw=None):
    d = pymupdf.open(path)
    if pw:
        assert d.authenticate(pw)
    return [p.get_text().strip() for p in d]


def open_doc(path, pw=None):
    return PdfDocument(load_source(path, pw), path=path)


def uids(doc, *idx):
    return [doc.pages[i].uid for i in idx]


def test_move_delete_rotate_undo(tmp_path):
    doc = open_doc(make(tmp_path / "a.pdf"))
    assert not doc.dirty
    doc.move(uids(doc, 0, 3), 3)            # A1,A4 -> A3'ün arkasına
    assert [p.index for p in doc.pages] == [1, 2, 0, 3, 4]
    doc.delete(uids(doc, 0))
    doc.rotate(uids(doc, 1))
    write_pdf(doc.pages, doc.base, doc.path)
    doc.mark_saved(doc.path, doc.pages)
    assert not doc.dirty
    assert texts(doc.path) == ["A3", "A1", "A4", "A5"]
    assert [p.rotation for p in pymupdf.open(doc.path)] == [0, 90, 0, 0]
    # kaydettikten sonra da geri alınabilir
    while doc.undo():
        pass
    assert doc.dirty
    write_pdf(doc.pages, doc.base, doc.path)
    assert texts(doc.path) == ["A1", "A2", "A3", "A4", "A5"]


def test_noop_move_keeps_clean(tmp_path):
    doc = open_doc(make(tmp_path / "a.pdf"))
    doc.move(uids(doc, 2), 2)
    doc.move(uids(doc, 2), 3)
    assert not doc.dirty and not doc.can_undo


def test_cannot_delete_everything(tmp_path):
    doc = open_doc(make(tmp_path / "a.pdf", 2))
    with pytest.raises(PdfError):
        doc.delete(uids(doc, 0, 1))
    assert len(doc.pages) == 2


def test_insert_between_keeps_toc(tmp_path):
    doc = open_doc(make(tmp_path / "a.pdf", 3, "A", toc=True))
    doc.insert([load_source(make(tmp_path / "b.pdf", 2, "B", toc=True))], 1)
    out = tmp_path / "çıktı ğüş.pdf"
    write_pdf(doc.pages, doc.base, out)
    assert texts(out) == ["A1", "B1", "B2", "A2", "A3"]
    assert [(t[1], t[2]) for t in pymupdf.open(out).get_toc()] == [
        ("A-bolum1", 1), ("B-bolum1", 2), ("B-bolum2", 3), ("A-bolum2", 4), ("A-bolum3", 5)]


def test_images_lossless_and_exif(tmp_path):
    im = Image.effect_noise((400, 200), 60).convert("RGB")
    exif = Image.Exif()
    exif[274] = 6
    im.save(tmp_path / "foto.jpg", quality=80, exif=exif.tobytes())
    src = load_source(tmp_path / "foto.jpg")
    w, h = src.sizes[0]
    assert h > w
    d = pymupdf.open(stream=src.data)
    embedded = d.extract_image(d[0].get_images()[0][0])
    a = Image.open(io.BytesIO(embedded["image"])).convert("RGB")
    assert a.tobytes() == Image.open(tmp_path / "foto.jpg").convert("RGB").tobytes()
    for ext in ("png", "bmp", "gif", "webp", "tif"):
        im.save(tmp_path / f"r.{ext}")
        assert load_source(tmp_path / f"r.{ext}").page_count == 1
    im.save(tmp_path / "cok.tif", save_all=True, append_images=[im, im])
    assert load_source(tmp_path / "cok.tif").page_count == 3


def test_encrypted_stays_encrypted(tmp_path):
    p = make(tmp_path / "s.pdf", 3, "S", encryption=pymupdf.PDF_ENCRYPT_AES_256,
             user_pw="gizli", owner_pw="gizli")
    with pytest.raises(PasswordRequired):
        load_source(p)
    with pytest.raises(PasswordRequired) as e:
        load_source(p, "yanlış")
    assert e.value.wrong
    doc = open_doc(p, "gizli")
    doc.move(uids(doc, 2), 0)
    write_pdf(doc.pages, doc.base, p)
    assert pymupdf.open(p).needs_pass
    assert texts(p, "gizli") == ["S3", "S1", "S2"]
    plain = open_doc(make(tmp_path / "a.pdf", 1))
    assert not plain.loses_encryption
    plain.insert([load_source(p, "gizli")], 1)
    assert plain.loses_encryption


def test_owner_restricted_stays_restricted(tmp_path):
    p = make(tmp_path / "o.pdf", 2, "O", encryption=pymupdf.PDF_ENCRYPT_AES_256,
             user_pw="", owner_pw="sahip", permissions=pymupdf.PDF_PERM_PRINT)
    doc = open_doc(p)
    doc.rotate(uids(doc, 0))
    write_pdf(doc.pages, doc.base, tmp_path / "o2.pdf")
    d = pymupdf.open(tmp_path / "o2.pdf")
    assert d.metadata["encryption"] and not d.permissions & pymupdf.PDF_PERM_MODIFY


def test_split(tmp_path):
    doc = open_doc(make(tmp_path / "a.pdf"))
    parts = split_pages(doc.pages, uids(doc, 1, 2))
    assert [len(p) for p in parts] == [2, 1, 2]
    for i, part in enumerate(parts):
        write_pdf(part, doc.base, tmp_path / f"p{i}.pdf")
    assert texts(tmp_path / "p2.pdf") == ["A4", "A5"]
    assert unique_path(tmp_path / "p0.pdf").name == "p0 (2).pdf"


def test_failed_save_keeps_original(tmp_path, monkeypatch):
    p = make(tmp_path / "a.pdf")
    before = p.read_bytes()
    doc = open_doc(p)
    monkeypatch.setattr("core.pdf_document.os.replace",
                        lambda *a: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(PdfError):
        write_pdf(doc.pages, doc.base, p)
    assert p.read_bytes() == before
    assert [f.name for f in tmp_path.iterdir()] == ["a.pdf"]


def test_corrupt_and_missing(tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"bu pdf degil")
    (tmp_path / "x.png").write_bytes(b"bu resim degil")
    for n in ("x.pdf", "x.png", "yok.pdf", "x.xyz"):
        with pytest.raises(PdfError):
            load_source(tmp_path / n)


def test_turkish_search_and_rotation(tmp_path):
    font = next((f for f in ("C:/Windows/Fonts/arial.ttf",
                             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
                 if Path(f).exists()), None)
    if not font:
        pytest.skip("yazı tipi yok")
    d = pymupdf.open()
    page = d.new_page()
    page.insert_font(fontname="F", fontfile=font)
    page.insert_text((50, 50), "İSTANBUL ISPARTA ışık", fontname="F")
    page.set_rotation(90)
    d.save(tmp_path / "t.pdf")
    ref = load_source(tmp_path / "t.pdf").refs()[0]
    for needle in ("istanbul", "ısparta", "ISPARTA", "IŞIK", "ışık"):
        assert len(find_on_page(ref, needle)) == 1, needle
    r = find_on_page(ref, "ısparta")[0]
    assert r.right() <= ref.size[0] and r.left() > ref.size[0] / 2
