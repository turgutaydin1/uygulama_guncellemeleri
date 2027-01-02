"""İmzalı güncelleme, taşınabilir sürüm, lisanslar ve yayın araçları."""
import base64
import hashlib
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtWidgets import QLabel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import config, placer, settings, updater  # noqa: E402
from tests.test_ui import app, make, wait, win  # noqa: E402,F401
from tools import anahtar, yayin  # noqa: E402
from ui import about_dialog, main_window as mw  # noqa: E402

KEY = Ed25519PrivateKey.generate()
PUBLIC = anahtar.public_of(KEY)
BODY = b"kurulum dosyasi" * 100
SHA = hashlib.sha256(BODY).hexdigest()
URL = config.UPDATE_DOWNLOADS + "pdfpratik-win-v9.0.0/PDFPratik_Kurulum_9.0.0.exe"


def manifest(when="2027-01-05T10:00:00Z", **windows):
    block = {"latest_version": "9.0.0", "min_supported_version": "1.0.0", "force_update": False, "download_url": URL, "sha256": SHA,
             "portable_download_url": URL[:-4] + ".zip", "portable_sha256": "b" * 64, "changelog": ["Hız", "<b>x</b>"]} | windows
    return json.dumps({"app": "PDFPratik", "schema_version": 1, "updated_at": when, "platforms": {"windows": block}}).encode()


def sign(data, key=KEY):
    return base64.b64encode(key.sign(data))


class Reply:
    def __init__(self, body=b"", status=200, headers=None):
        self.content, self.status_code, self.headers = body, status, {"Content-Length": str(len(body))} | (headers or {})
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def raise_for_status(self): pass
    def iter_content(self, n): return [self.content[:5], self.content[5:]]


@pytest.fixture
def net(monkeypatch, tmp_path, win):  # noqa: F811
    """Sahte ağ: adres -> cevap."""
    import requests
    answers, asked = {}, []

    def get(url, **o):
        assert url.startswith("https://") and o["verify"] is True and o["timeout"] == 10 and o["allow_redirects"] is False
        assert not any(k.lower() == "authorization" for k in o["headers"])
        asked.append(url)
        a = answers.get(url, Reply(status=404))
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(updater, "UPDATES_ON", True)
    monkeypatch.setattr(updater, "UPDATE_PUBLIC_KEY_B64", PUBLIC)
    monkeypatch.setattr(updater, "data_dir", lambda: tmp_path / "veri")
    answers["asked"] = asked
    return answers


def check():
    got = []
    t = updater.UpdateCheck()
    t.result.connect(lambda text, release: got.append((text, release)))
    t.run()
    return got[0]


def publish(net, data, signature=None):
    net[config.UPDATE_MANIFEST_URL], net[config.UPDATE_SIGNATURE_URL] = Reply(data), Reply(signature or sign(data))


def test_signature(net):
    data = manifest()
    publish(net, data)
    text, release = check()
    assert release.version == "9.0.0" and release.date == "05.01.2027" and release.sha256 == SHA and not release.important
    publish(net, data.replace(b"9.0.0", b"9.0.1", 1), sign(data))      # tek harf değişti
    assert check()[1] is None and "imza" in check()[0]
    publish(net, data, sign(data, Ed25519PrivateKey.generate()))       # başkasının anahtarı
    assert check()[1] is None
    for bad in (b"bozuk", b"", b"\xff\xfe"):
        net[config.UPDATE_SIGNATURE_URL] = Reply(bad)
        assert check()[1] is None and "imza" in check()[0]
    del net[config.UPDATE_SIGNATURE_URL]                                # imza dosyası yok
    assert check()[1] is None and "imzasız" in check()[0]


def test_versions(net):
    read = updater.read_manifest
    assert read(manifest(latest_version="1.0.0"), current="1.0.0")[0] is None
    assert read(manifest(latest_version="0.9"), current="1.0.0")[0] is None     # geriye dönmez
    assert read(manifest(latest_version="1.10.0"), current="1.9.0")[0].version == "1.10.0"
    assert read(manifest(force_update=True))[0].important
    assert read(manifest(min_supported_version="2.0"), current="1.0.0")[0].important
    r = read(manifest(), portable=True)[0]
    assert r.url.endswith(".zip") and r.sha256 == "b" * 64
    for bad in ("http://github.com/a", "https://github.com/baska/depo/releases/download/a.exe", URL.replace("9.0.0/", "../"), ""):
        with pytest.raises(updater.Untrusted):
            read(manifest(download_url=bad))
    with pytest.raises(updater.Untrusted):
        read(manifest(sha256="kisa"))
    publish(net, manifest("2027-02-01T00:00:00Z"))
    assert check()[1]
    publish(net, manifest("2027-01-01T00:00:00Z"))   # eski ama imzalı bilgi yeniden sunuldu
    assert check()[1] is None and "eski" in check()[0]


def test_hosts(net):
    for bad in ("http://github.com/a", "https://github.com.evil.com/a", "https://api.github.com/a", "https://x@github.com/a",
                "https://github.com:8443/a", "file:///a", "https://[bozuk"):
        assert not updater.trusted(bad), bad
    assert updater.trusted("https://release-assets.githubusercontent.com/a?x=1")
    net[config.UPDATE_MANIFEST_URL] = Reply(status=302, headers={"Location": "http://github.com/a"})
    assert check()[1] is None and "beklenmeyen" in check()[0]
    net[config.UPDATE_MANIFEST_URL] = Reply(status=302, headers={"Location": "https://evil.com/a"})
    assert check()[1] is None and all("evil" not in u for u in net["asked"])     # oraya hiç gidilmedi


def test_offline(net):
    import requests
    assert check() == ("Henüz yayınlanmış bir sürüm yok.", None)
    for problem in (requests.ConnectionError(), requests.Timeout()):
        net[config.UPDATE_MANIFEST_URL] = problem
        assert check()[1] is None and "Bağlantı" in check()[0]
    publish(net, b"{bozuk")
    assert check() == ("Güncelleme bilgisi okunamadı.", None)
    publish(net, b"x" * 300_000)
    assert check()[1] is None


def test_no_key_no_update(monkeypatch):
    monkeypatch.setattr(updater, "UPDATES_ON", False)
    assert check() == ("Bu sürümde güncelleme kapalı.", None)


def download(release):
    got = []
    t = updater.UpdateDownload(release)
    t.done.connect(lambda p: got.append(Path(p)))
    t.failed.connect(lambda message, alarming: got.append((message, alarming)))
    t.run()
    return got[0]


def test_download(net, tmp_path):
    moved = "https://release-assets.githubusercontent.com/dosya"
    net[URL], net[moved] = Reply(status=302, headers={"Location": moved}), Reply(BODY)
    path = download(updater.Release("9", (), URL, SHA))
    assert path.read_bytes() == BODY and path.name == "PDFPratik_Kurulum_9.0.0.exe"
    assert updater.intact(path, updater.Release("9", (), URL, SHA))
    path.write_bytes(BODY + b"x")
    assert not updater.intact(path, updater.Release("9", (), URL, SHA))
    message, alarming = download(updater.Release("9", (), URL, "0" * 64))
    assert alarming and "GÜVENLİK" in message  # ayrı uyarı penceresi çıkar, yazının sözlerine bakılmaz
    assert not list((tmp_path / "veri").rglob("*.exe"))
    net[moved] = Reply(status=302, headers={"Location": "https://evil.com/x"})
    message, alarming = download(updater.Release("9", (), URL, SHA))
    assert "beklenmeyen" in message and not alarming


# ---------------------------------------------------------------- pencereler

def test_update_window(win, monkeypatch):  # noqa: F811
    r = updater.Release("9.0.0", ("Hız", "<b>x</b>"), URL, SHA, "05.01.2027", True)
    d = about_dialog.UpdateDialog(win, r, win)
    assert "•  <b>x</b>" in d.notes.toPlainText() and any("önemli" in x.text() for x in d.findChildren(QLabel))
    assert d.later.isEnabled() and settings.update_reminder_due()     # önemli olsa da program kilitlenmez
    d.later.click()
    assert not settings.update_reminder_due()
    d = about_dialog.UpdateDialog(win, r, win)
    d._downloaded("/tmp/x.exe")
    assert "kaynak kod" in d.status.text()


@pytest.mark.parametrize("portable", [False, True])
def test_update_starts_after_window_closes(win, monkeypatch, tmp_path, portable):  # noqa: F811
    file = tmp_path / "PDFPratik.zip"
    file.write_bytes(BODY)
    calls, close = [], [False, True]
    monkeypatch.setattr(about_dialog, "FROZEN", True)
    monkeypatch.setattr(about_dialog, "PORTABLE", portable)
    monkeypatch.setattr(about_dialog, "EXE_DIR", tmp_path)
    monkeypatch.setattr(about_dialog, "ask", lambda *a, **k: True)
    monkeypatch.setattr(placer, "unpack", lambda f: calls.append("unpack") or f)
    monkeypatch.setattr(placer, "run_setup", lambda f: calls.append("setup"))
    monkeypatch.setattr(placer, "start_swap", lambda f: calls.append("swap"))
    shown = []
    monkeypatch.setattr(about_dialog, "show_error", lambda p, t: shown.append(t))

    class Window:
        def close(self): return close.pop(0)
    release = updater.Release("9", (), URL, SHA)
    for _ in range(2):  # ilkinde kullanıcı kapatmaktan vazgeçer
        about_dialog.UpdateDialog(win, release, Window())._downloaded(str(file))
    assert [c for c in calls if c != "unpack"] == ["swap" if portable else "setup"]
    file.write_bytes(b"degisti")
    about_dialog.UpdateDialog(win, release, Window())._downloaded(str(file))
    assert "değişmiş" in shown[0] and len([c for c in calls if c != "unpack"]) == 1


def test_asks_before_first_check(win, monkeypatch):  # noqa: F811
    started, answers = [], [None, "no"]
    settings._store().remove("check_updates")
    monkeypatch.setattr(mw.UpdateCheck, "start", lambda self: started.append(1))
    monkeypatch.setattr(mw, "ask", lambda *a, **k: answers.pop(0))
    win._check_updates()
    assert not settings.update_asked() and not started
    win._check_updates()
    assert settings.update_asked() and not settings.check_updates() and not started
    settings.set_check_updates(True)
    win._check_updates()
    assert started == [1]


def test_about_has_three_tabs(win):  # noqa: F811
    d = about_dialog.AboutDialog(win)
    d.show()
    assert [d.tabs.tabText(i) for i in range(3)] == ["Hakkında", "Kullanım Koşulları ve Telif", "Açık Kaynak Lisansları"]
    assert "AGPL" in d.notice.toPlainText() and "Turgut Aydın" in d.notice.toPlainText()
    seen = []
    for b in d.license_buttons:
        b.click()
        seen.append(d.license_view.toPlainText())
    assert "PySide6" in seen[0] and "AFFERO" in seen[1] and "LESSER" in seen[2] and "GENERAL PUBLIC LICENSE" in seen[3]
    d.reject()


# ---------------------------------------------------------------- taşınabilir sürüm

def program(folder, mark):
    (folder / "_internal" / "alt").mkdir(parents=True)
    (folder / "PDFPratik.exe").write_text(mark)
    (folder / "_internal" / "alt" / "a.dll").write_text(mark)
    (folder / config.EDITION_FILE).write_text("tasinabilir")
    return folder


def test_swap_keeps_user_data(tmp_path, monkeypatch):
    old, new = program(tmp_path / "eski", "1"), program(tmp_path / "yeni", "2")
    (old / "_internal" / "fazla.dll").write_text("1")
    (old / "Veriler").mkdir()
    (old / "Veriler" / "ayarlar.ini").write_text("benim")
    placer.swap(new, old)
    assert (old / "PDFPratik.exe").read_text() == "2" and not (old / "_internal" / "fazla.dll").exists()
    assert (old / "Veriler" / "ayarlar.ini").read_text() == "benim"
    placer.clean(old)
    assert not list(old.glob("*.eski"))
    # yarıda hata: eskisi geri gelir
    newer = program(tmp_path / "uc", "3")
    real = placer.shutil.copytree
    monkeypatch.setattr(placer.shutil, "copytree", lambda *a, **k: real(*a, **k) and (_ for _ in ()).throw(OSError("disk dolu")))
    with pytest.raises(placer.PlaceError):
        placer.swap(newer, old)
    assert (old / "PDFPratik.exe").read_text() == "2" and (old / "_internal" / "alt" / "a.dll").read_text() == "2"
    assert not list(old.glob("*.eski"))


def test_update_keeps_install_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "PF"))
    assert placer.for_everyone(tmp_path / "PF" / "PDFPratik") and not placer.for_everyone(tmp_path / "Kullanici" / "PDFPratik")
    ran = []
    monkeypatch.setattr(placer, "_run", lambda *a: ran.append(a))
    placer.run_setup(tmp_path / "k.exe")
    assert "/CURRENTUSER" in ran[0] and "/SILENT" in ran[0]


def test_unpack(tmp_path):
    good, bad, half = (tmp_path / n for n in ("iyi.zip", "kotu.zip", "yarim.zip"))
    with zipfile.ZipFile(good, "w") as z:
        for f in program(tmp_path / "p", "1").rglob("*"):
            z.write(f, f"PDFPratik/{f.relative_to(tmp_path / 'p')}")
    assert (placer.unpack(good) / "PDFPratik.exe").exists()
    for path, name in ((bad, "../disari.txt"), (half, "PDFPratik/PDFPratik.exe")):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(name, "x")
        with pytest.raises(placer.PlaceError):
            placer.unpack(path)
    assert not (tmp_path / "disari.txt").exists()


def test_portable_leaves_no_trace(tmp_path, monkeypatch):
    from core import recovery, share, signatures
    monkeypatch.setattr(config, "PORTABLE", True)
    monkeypatch.setattr(config, "EXE_DIR", tmp_path)
    monkeypatch.setattr(settings, "PORTABLE", True)
    assert config.data_dir() == tmp_path / "Veriler"
    settings.set_theme("dark")
    settings._store().sync()
    assert "dark" in (tmp_path / "Veriler" / "ayarlar.ini").read_text()
    for m in (recovery, share, signatures, updater):
        assert tmp_path / "Veriler" in m.folder().parents


# ---------------------------------------------------------------- yayın araçları

def test_key_is_never_replaced(tmp_path):
    secret, public = tmp_path / "gizli" / "k.pem", tmp_path / "k.pub"
    key, fresh = anahtar.load(secret, public)
    assert fresh and public.read_text() == anahtar.public_of(key) and b"PRIVATE" in secret.read_bytes()
    assert not anahtar.load(secret, public)[1]
    body = secret.read_bytes()
    secret.unlink()
    with pytest.raises(anahtar.KeyProblem):
        anahtar.load(secret, public)
    assert not secret.exists()
    public.write_text(PUBLIC)
    secret.write_bytes(body)
    with pytest.raises(anahtar.KeyProblem):
        anahtar.load(secret, public)
    assert ROOT not in anahtar.SECRET.parents


def test_release_files(tmp_path):
    files = {"setup": tmp_path / "PDFPratik_Kurulum_9.exe", "portable": tmp_path / "PDFPratik_Portable_9.zip"}
    for f in files.values():
        f.write_bytes(f.name.encode())
    old = json.loads((ROOT / "kurulum" / "manifest.json").read_text(encoding="utf-8"))
    old["platforms"]["android"]["latest_version"] = "3.1"
    data = yayin.manifest(files, old, ["Bir"], datetime(2027, 1, 2, tzinfo=timezone.utc))
    updater.verify(data, sign(data), PUBLIC)
    root = json.loads(data)
    assert root["platforms"]["android"]["latest_version"] == "3.1" and set(root["platforms"]) == {"windows", "android", "ios"}
    for portable, name in ((False, "setup"), (True, "portable")):
        r = updater.read_manifest(data, portable, "0.1")[0]
        assert r.sha256 == hashlib.sha256(files[name].read_bytes()).hexdigest() and r.name == files[name].name


def test_source_package_has_no_secret(tmp_path):
    yayin.source(tmp_path / "k.zip")
    with zipfile.ZipFile(tmp_path / "k.zip") as z:
        names = z.namelist()
        assert any(n.endswith("/main.py") for n in names) and any(n.endswith("/LICENSE") for n in names)
        assert not [n for n in names if re.search(r"\.(pem|key)$|\.venv|cikti/|yedek/|CLAUDE_|__pycache__", n)]
    code = "".join(p.read_text(encoding="utf-8") for f in ("core", "ui", "tools") for p in (ROOT / f).glob("*.py"))
    assert not re.search(r"ghp_\w{20}|github_pat_\w{20}|BEGIN PRIVATE KEY-----\n", code)
