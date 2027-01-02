"""Store sürümünün sağ tık menüsü, kurulu sürümünkiyle aynı mı?"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from core import shell
from core.lang import LANGUAGES
from tools import magaza

CODE = (Path(__file__).resolve().parent.parent / "kurulum" / "magaza" / "sagtik" / "sagtik.cpp").read_text(encoding="utf-8")
GROUPS = {"PDF": shell.PDF, "OFFICE": shell.OFFICE, "IMAGE": shell.IMAGES}


def test_same_menu_as_installed_edition():
    found = {key: {k.strip() for k in kinds.split("|")} for key, kinds in re.findall(r'\{L"(\w+)", ([A-Z| ]+), (?:true|false)\}', CODE)}
    assert set(found) == set(shell.ACTIONS)
    for group, kinds in GROUPS.items():
        assert {key for key, groups in found.items() if group in groups} == set(shell.MENUS[kinds])
        assert all(f'L"{ext}"' in CODE for ext in kinds)


def test_package_declares_every_type():
    root = ET.fromstring(magaza._manifest("CN=Deneme", "Deneme.PDFPratik", "Deneme"))
    types = [e.get("Type") for e in root.iter() if e.tag.endswith("}ItemType")]
    assert sorted(types) == sorted(e for kinds in shell.MENUS for e in kinds)
    server = next(e for e in root.iter() if e.tag.endswith("}Class"))
    assert server.get("Path") == magaza.MENU_DLL.name and magaza.MENU_DLL.exists()
    assert {e.get("Clsid") for e in root.iter() if e.tag.endswith("}Verb")} == {server.get("Id")}


def test_menu_is_written_in_every_language():
    rows = [line.split("\t") for line in magaza.menu_texts().splitlines()]
    assert all(len(r) == 3 and r[2] for r in rows) and len(rows) == len(LANGUAGES) * len(shell.ACTIONS)
