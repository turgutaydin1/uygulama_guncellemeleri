"""Hızlı paylaşma."""
import os
import sys
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import share  # noqa: E402
from tests.test_ui import app, make, wait, win  # noqa: E402,F401
from ui import main_window as mw, share as ui_share, widgets  # noqa: E402


@pytest.fixture
def opened(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(share, "_open", seen.append)
    monkeypatch.setattr(share, "folder", lambda: tmp_path / "paylasilan")
    (tmp_path / "paylasilan").mkdir()
    ui_share._own.cache_clear()
    yield seen
    if ui_share._card is not None and ui_share.isValid(ui_share._card):
        ui_share._card.close()
    ui_share._card = None
    ui_share._own.cache_clear()


def pasted():
    data = QApplication.clipboard().mimeData()
    return [u.toLocalFile() for u in data.urls()] if data else []


def test_targets(app, tmp_path, opened, monkeypatch):  # noqa: F811
    a = make(tmp_path / "Bütçe raporu.pdf", 1)
    assert share.send("whatsapp", [a]) and pasted() == [a] and opened == ["https://web.whatsapp.com/"]
    monkeypatch.setattr(share, "installed", lambda t: True)
    share.send("whatsapp", [a])
    assert opened[-1] == "whatsapp://"
    assert share.send("gmail", [a]) and "su=B%C3%BCt%C3%A7e%20raporu" in opened[-1]
    assert share.send("outlook", [a]) and opened[-1].startswith("https://outlook.live.com/")
    ran = []
    monkeypatch.setattr(share, "program", lambda t: "C:/Telegram.exe")
    monkeypatch.setattr(share.subprocess, "Popen", ran.append)
    assert not share.send("telegram", [a]) and ran == [["C:/Telegram.exe", "-sendpath", a]]
    b = make(tmp_path / "b.pdf", 1)
    assert share.send("telegram", [a, b]) and pasted() == [a, b]
    assert not share.send("copy", [b]) and pasted() == [b]
    with pytest.raises(share.ShareError, match="bulunamadı"):
        share.send("copy", [tmp_path / "yok.pdf"])
    with pytest.raises(share.ShareError):
        share.send("windows", [a, b])


def test_open_document(win, tmp_path, opened, monkeypatch):  # noqa: F811
    path = make(tmp_path / "A.pdf", 3)
    win.open_paths([path])
    win._share("whatsapp")
    assert pasted() == [path] and "Dosyayı Ekle" in win.toast.text()  # değişmemişse dosyanın kendisi
    before = Path(path).read_bytes()
    doc = win.view.document
    doc.delete([doc.pages[0].uid])
    win._share("whatsapp")
    copy = Path(pasted()[0])
    assert copy.name == "A.pdf" and copy != Path(path) and pymupdf.open(copy).page_count == 2
    assert Path(path).read_bytes() == before and doc.dirty  # asıl dosyaya dokunulmaz, iş kaydedilmiş sayılmaz
    os.utime(copy.parent, (time.time() - 5 * 86400,) * 2)
    share.sweep()
    assert not copy.exists()


def test_card_adds_the_file(win, tmp_path, opened, monkeypatch):  # noqa: F811
    from ui import paste_card
    a = make(tmp_path / "A.pdf", 1)
    pressed, front = [], ["Hesap Makinesi"]
    monkeypatch.setattr(paste_card, "press_paste", lambda: pressed.append(1))
    monkeypatch.setattr(paste_card, "front_title", lambda: front[0])
    assert ui_share.send(win, "whatsapp", [a])
    card = ui_share._card
    assert card.isVisible() and [u.toLocalFile() for u in card.file.mime().urls()] == [a]
    card.add.click()
    assert not pressed and "Önce" in card.text.text()  # başka programa tuş gönderilmez
    front[0] = "WhatsApp"
    card.add.click()
    assert pressed == [1] and "Gönder" in card.text.text()
    ui_share.send(win, "gmail", [a])
    wait(30)
    assert ui_share._card.key == "gmail" and ui_share._card is not card  # tek kart durur
    ui_share._card.close()


def test_big_mail_warns(win, tmp_path, opened, monkeypatch):  # noqa: F811
    big = tmp_path / "b.pdf"
    with open(big, "wb") as f:
        f.truncate(share.MAIL_LIMIT + 1)
    asked = []
    monkeypatch.setattr(ui_share, "ask", lambda *a, **k: asked.append(a[1]))
    assert not ui_share.send(win, "gmail", [big]) and "25 MB" in asked[0] and not opened
    assert not share.too_big("whatsapp", [big])


def test_saved_dialog_and_right_click(win, tmp_path, opened, monkeypatch):  # noqa: F811
    a, b = make(tmp_path / "A.pdf", 1), make(tmp_path / "B.pdf", 1)
    seen = []

    def run(dialog):
        dialog.show()
        row = dialog.share if hasattr(dialog, "share") else dialog.row
        seen.append(sorted(row.buttons))
        row.buttons["copy"].click()
        assert pasted() == row.paths or pasted() == [str(p) for p in row.paths]
        assert "kopyalandı" in row.note.text() and dialog.isVisible()
        dialog.hide()
    monkeypatch.setattr(widgets.Dialog, "exec", run)
    widgets.show_saved(win, [Path(a)])
    win.run_job("paylas", [a, b])
    assert "windows" in seen[0] and "windows" not in seen[1] and "whatsapp" in seen[1]
    assert not win.views  # paylaşmak için dosya açılmaz


def test_user_picture_is_used(win, tmp_path, opened, monkeypatch):  # noqa: F811
    from PIL import Image
    (tmp_path / "paylas").mkdir()
    Image.new("RGB", (64, 64), (10, 200, 30)).save(tmp_path / "paylas" / "gmail.png")
    monkeypatch.setattr(ui_share, "ICONS_DIR", tmp_path)
    image = ui_share.target_icon(share.BY_KEY["gmail"]).pixmap(20, 20).toImage()
    assert image.pixelColor(10, 10).green() > 180
    win._share_icons()
    assert all(not x.icon().isNull() for x in win.share_menu.actions())
    assert mw.ShareDialog
