"""Word için "görünümü koru" yöntemi: zemin resmi + yerinde duran, düzenlenebilir yazı kutuları."""
from __future__ import annotations

import io
import itertools
import re
from typing import Callable, Optional
from xml.sax.saxutils import escape

import pymupdf
from docx.enum.section import WD_SECTION
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt

BACKGROUND_DPI = 200
DESIGN_RATIO = 0.06  # sayfanın bu kadarından fazlası yazı dışı renkse tasarımlı sayılır
EMU = 12700

_ids = itertools.count(1000)
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
       'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"')

FontPicker = Callable[[str, int, str, float, float], tuple[str, int]]


def _lines(page) -> list[dict]:
    """Görünür, yatay yazı satırları. Eğik/dikey yazılar zemin resminde kalır."""
    result = []
    for number, block in enumerate(page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]):
        for line in block.get("lines", ()):
            if abs(line["dir"][0] - 1) > 0.01:
                continue
            spans = [s for s in line["spans"] if s["text"]]
            while spans and not spans[0]["text"].strip():
                spans.pop(0)
            while spans and not spans[-1]["text"].strip():
                spans.pop()
            if spans:
                result.append({"block": number, "spans": spans, "x0": spans[0]["bbox"][0],
                               "x1": spans[-1]["bbox"][2], "y": spans[0]["origin"][1],
                               "size": max(s["size"] for s in spans),
                               "hidden": all(s.get("alpha", 255) == 0 for s in spans)})
    return result


def text_free_copy(data: bytes, number: int) -> tuple[pymupdf.Document, list[dict]]:
    """Yazıları (kutulara taşınacak olanları) silinmiş tek sayfalık kopya."""
    source = pymupdf.open(stream=data, filetype="pdf")
    try:
        doc = pymupdf.open()
        doc.insert_pdf(source, from_page=number, to_page=number)
    finally:
        source.close()
    page = doc[0]
    lines = _lines(page)
    for line in lines:
        for s in line["spans"]:
            x0, y0, x1, y1 = s["bbox"]
            pad = (y1 - y0) * 0.35
            page.add_redact_annot(pymupdf.Rect(x0, y0 + pad, x1, y1 - pad), fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    return doc, lines


def ink_ratio(doc: pymupdf.Document) -> float:
    """Yazılar silindikten sonra sayfanın ne kadarı beyaz değil?"""
    pix = doc[0].get_pixmap(dpi=36, colorspace=pymupdf.csGRAY, alpha=False)
    data = pix.samples
    return sum(1 for v in data if v < 247) / max(len(data), 1)


def _groups(lines: list[dict]) -> list[tuple[str, list[dict]]]:
    """Alt alta gelen, aynı hizadaki satırları tek yazı kutusunda toplar."""
    groups: list[tuple[str, list[dict]]] = []
    for line in lines:
        if groups:
            align, members = groups[-1]
            last = members[-1]
            step = line["y"] - last["y"]
            fits = (line["block"] == last["block"] and 0.8 * line["size"] < step < 2.2 * line["size"]
                    and abs(line["size"] - last["size"]) < 0.15 * last["size"])
            if fits and len(members) > 1:
                fits = abs(step - (members[1]["y"] - members[0]["y"])) < 0.1 * line["size"]
            if fits:
                options = [name for name, near in (
                    ("left", abs(line["x0"] - last["x0"]) < 1.5),
                    ("center", abs(line["x0"] + line["x1"] - last["x0"] - last["x1"]) < 3),
                    ("right", abs(line["x1"] - last["x1"]) < 1.5)) if near]
                if len(members) == 1 and options:
                    groups[-1] = (options[0], [*members, line])
                    continue
                if align in options:
                    members.append(line)
                    continue
        groups.append(("left", [line]))
    return groups


def _run(span: dict, pick: FontPicker) -> str:
    text = _BAD.sub("", span["text"])
    flags = span["flags"]
    low = span["font"].lower()
    bold = bool(flags & 16) or any(k in low for k in ("bold", "black", "heavy"))
    italic = bool(flags & 2) or "italic" in low or "oblique" in low
    family, scale = pick(span["font"], flags | (16 if bold else 0) | (2 if italic else 0), text,
                         span["size"], span["bbox"][2] - span["bbox"][0])
    half = max(2, round(span["size"] * 2))
    name = escape(family, {'"': "&quot;"})
    return (f'<w:r><w:rPr><w:rFonts w:ascii="{name}" w:hAnsi="{name}" w:cs="{name}" w:eastAsia="{name}"/>'
            f'{"<w:b/>" if bold else ""}{"<w:i/>" if italic else ""}<w:color w:val="{span["color"] & 0xFFFFFF:06X}"/>'
            f'{f"""<w:w w:val="{scale}"/>""" if scale != 100 else ""}'
            f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>')


def _anchor(x: float, y: float, w: float, h: float, behind: bool, z: int, graphic: str) -> str:
    n = next(_ids)
    return (f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{z}" '
            f'behindDoc="{int(behind)}" locked="0" layoutInCell="1" allowOverlap="1">'
            f'<wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{round(x * EMU)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{round(y * EMU)}</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{max(1, round(w * EMU))}" cy="{max(1, round(h * EMU))}"/>'
            f'<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/><wp:docPr id="{n}" name="PDFPratik {n}"/>'
            f'<wp:cNvGraphicFramePr/>{graphic}</wp:anchor>')


def _text_box(align: str, members: list[dict], z: int, pick: FontPicker) -> str:
    size = members[0]["size"]
    leading = (members[-1]["y"] - members[0]["y"]) / (len(members) - 1) if len(members) > 1 else size * 1.2
    x0, x1 = min(m["x0"] for m in members), max(m["x1"] for m in members)
    top = members[0]["y"] - 0.8 * leading  # Word, sabit satır aralığında tabanı %80'e koyar
    slack = 6.0
    if align == "center":
        x0, x1 = x0 - slack, x1 + slack
    elif align == "right":
        x0 -= 2 * slack
    else:
        x1 += 2 * slack
    runs = "<w:r><w:br/></w:r>".join("".join(_run(s, pick) for s in m["spans"]) for m in members)
    w, h = x1 - x0, leading * len(members) + 2
    graphic = (
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        '<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/>'
        f'<a:ext cx="{round(w * EMU)}" cy="{round(h * EMU)}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>'
        f'<wps:txbx><w:txbxContent><w:p><w:pPr><w:spacing w:before="0" w:after="0" '
        f'w:line="{max(20, round(leading * 20))}" w:lineRule="exact"/><w:jc w:val="{align}"/></w:pPr>{runs}</w:p>'
        '</w:txbxContent></wps:txbx>'
        '<wps:bodyPr wrap="none" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t"><a:noAutofit/></wps:bodyPr>'
        '</wps:wsp></a:graphicData></a:graphic>')
    return ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
            + _anchor(x0, top, w, h, False, z, graphic)
            + '</w:drawing></mc:Choice></mc:AlternateContent></w:r>')


def _wipe(pix: pymupdf.Pixmap, box) -> None:
    """Görünür yazıya çevrilecek OCR satırının resimdeki izini, çevresindeki renkle kapatır."""
    k = BACKGROUND_DPI / 72
    area = pymupdf.IRect(int(box[0] * k) - 3, int(box[1] * k) - 2, int(box[2] * k) + 4, int(box[3] * k) + 3) & pix.irect
    if area.is_empty:
        return
    edge = [pix.pixel(x, y) for x in range(area.x0, area.x1, 3) for y in (area.y0, area.y1 - 1)]
    pix.set_rect(area, max(set(edge), key=edge.count))


def _background(document, doc: pymupdf.Document, hidden: list) -> Optional[str]:
    page = doc[0]
    pix = page.get_pixmap(dpi=BACKGROUND_DPI, alpha=False, colorspace=pymupdf.csRGB)
    for box in hidden:
        _wipe(pix, box)
    if pix.is_unicolor and pix.pixel(0, 0) == (255, 255, 255):
        return None
    png, jpg = pix.tobytes("png"), pix.tobytes("jpeg", jpg_quality=92)
    data = png if len(png) <= 1.5 * len(jpg) else jpg
    rid, _ = document.part.get_or_add_image(io.BytesIO(data))
    w, h = page.rect.width, page.rect.height
    graphic = (
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="Zemin"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{round(w * EMU)}" cy="{round(h * EMU)}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>')
    return f'<w:r><w:drawing>{_anchor(0, 0, w, h, True, 0, graphic)}</w:drawing></w:r>'


def add_page(document, doc: pymupdf.Document, lines: list[dict], pick: FontPicker) -> None:
    body = document.element.body
    empty = not document.paragraphs and not document.tables
    section = document.sections[0] if empty else document.add_section(WD_SECTION.NEW_PAGE)
    rect = doc[0].rect
    section.page_width, section.page_height = Pt(rect.width), Pt(rect.height)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Pt(20))
    section.header_distance = section.footer_distance = Pt(10)
    for cols in section._sectPr.findall(qn("w:cols")):  # önceki sayfanın sütunları miras kalmasın
        for child in list(cols):
            cols.remove(child)
        cols.set(qn("w:num"), "1")
    hidden = [(m["x0"], min(s["bbox"][1] for s in m["spans"]), m["x1"], max(s["bbox"][3] for s in m["spans"]))
              for m in lines if m["hidden"]]
    runs = [_background(document, doc, hidden) or ""]
    runs += [_text_box(align, members, 10 + z, pick) for z, (align, members) in enumerate(_groups(lines))]
    paragraph = parse_xml(
        f'<w:p {_NS}><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/></w:pPr>'
        f'{"".join(runs)}</w:p>')
    body.insert(len(body) - 1, paragraph)
