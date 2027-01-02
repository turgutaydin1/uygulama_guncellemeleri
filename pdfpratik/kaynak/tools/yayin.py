"""Dağıtım dosyalarını hazırlar. `kurulum_yap.bat` çağırır.

    python tools/yayin.py anahtar    imza anahtarını hazırlar (derlemeden önce)
    python tools/yayin.py tasinabilir   kurulumsuz sürümün paketini yapar
    python tools/yayin.py yayin      GitHub'a yüklenecek dosyaları toplar ve sürüm bilgisini imzalar
"""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.config import EDITION_FILE, UPDATE_DOWNLOADS  # noqa: E402
from core.version import APP_NAME, APP_VERSION  # noqa: E402
from tools import anahtar  # noqa: E402

OUT = ROOT / "cikti"
FOLDER = OUT / "PDFPratik"
SETUP = f"PDFPratik_Kurulum_{APP_VERSION}.exe"
ZIP = f"PDFPratik_Portable_{APP_VERSION}.zip"
SOURCE = f"PDFPratik_Kaynak_{APP_VERSION}.zip"
TAG = f"pdfpratik-win-v{APP_VERSION}"
TEMPLATE = ROOT / "kurulum" / "manifest.json"
NEWS = ROOT / "kurulum" / "yenilikler.txt"
SKIP = {".venv", "cikti", "yedek", "ornek", "__pycache__", ".pytest_cache", ".ruff_cache", ".git", "build", "dist", ".secrets"}


def _sha(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def keys() -> None:
    _, fresh = anahtar.load()
    if fresh:
        print("\nGuncelleme anahtarin uretildi. Bu dosyayi KIMSEYE VERME ve iki ayri yere yedekle:")
    print(f"  {anahtar.SECRET}")


def portable() -> None:
    """Klasör açılır, PDFPratik.exe'ye çift tıklanır. Bilgisayara hiçbir şey kurmaz."""
    path = OUT / ZIP
    path.unlink(missing_ok=True)
    notes = (ROOT / "kurulum" / "OKU_BENI.txt").read_text(encoding="utf-8")
    it = (ROOT / "kurulum" / "BILGI_ISLEM_ICIN.txt").read_text(encoding="utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(FOLDER.rglob("*")):
            if f.is_file() and "Veriler" not in f.relative_to(FOLDER).parts:
                z.write(f, f"PDFPratik/{f.relative_to(FOLDER).as_posix()}")
        z.writestr(f"PDFPratik/{EDITION_FILE}", "tasinabilir")
        z.writestr("PDFPratik/OKU_BENI.txt", "\ufeff" + notes.replace("\n", "\r\n"))
        digest = _sha(FOLDER / "PDFPratik.exe")
        z.writestr("PDFPratik/BILGI_ISLEM_ICIN.txt", "\ufeff" + it.format(version=APP_VERSION, sha256=digest).replace("\n", "\r\n"))
    print(f"  {path.name}: {path.stat().st_size // 1_000_000} MB")


def source(path: Path) -> None:
    """AGPL gereği programla birlikte yayınlanan kaynak kod. Gizli anahtar proje klasöründe hiç bulunmaz."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(ROOT.rglob("*")):
            rel = f.relative_to(ROOT)
            if not f.is_file() or SKIP & set(rel.parts) or f.suffix in (".pem", ".key", ".pyc") \
                    or f.name.startswith("CLAUDE_") or f.name in ("guncelleme.zip", "yer_ac.bat"):
                continue
            if b"PRIVATE KEY-----" in f.read_bytes() and f.suffix not in (".py", ".dll"):
                raise SystemExit(f"DURDURULDU: {rel} gizli anahtara benziyor.")
            z.write(f, f"PDFPratik-{APP_VERSION}/{rel.as_posix()}")


def manifest(files: dict[str, Path], old: dict, news: list[str], now: datetime) -> bytes:
    """Yalnızca Windows bölümü değişir; android ve ios bölümleri olduğu gibi kalır."""
    data = json.loads(json.dumps(old))
    data.update(app=APP_NAME, schema_version=1, updated_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    block = data["platforms"]["windows"]
    base = f"{UPDATE_DOWNLOADS}{TAG}/"
    block.update(latest_version=APP_VERSION, download_url=base + files["setup"].name, sha256=_sha(files["setup"]),
                 portable_download_url=base + files["portable"].name, portable_sha256=_sha(files["portable"]), changelog=news)
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def release() -> None:
    from core.updater import read_manifest, verify

    key, _ = anahtar.load()
    big, small = OUT / "GitHub" / "1_Releases", OUT / "GitHub" / "2_pdfpratik_klasoru"
    shutil.rmtree(OUT / "GitHub", ignore_errors=True)
    big.mkdir(parents=True)
    small.mkdir(parents=True)
    for name in (SETUP, ZIP):  # diskte ikinci kez yer kaplamasın diye taşınır
        shutil.move(OUT / name, big / name)
    source(big / SOURCE)
    news = [line.strip("-• \t\r") for line in NEWS.read_text(encoding="utf-8").splitlines() if line.strip()]
    data = manifest({"setup": big / SETUP, "portable": big / ZIP}, json.loads(TEMPLATE.read_text(encoding="utf-8")),
                    news, datetime.now(timezone.utc))
    signature = base64.b64encode(key.sign(data))
    verify(data, signature, anahtar.PUBLIC.read_text(encoding="ascii").strip())
    assert read_manifest(data, False, "0.0.1")[0] and read_manifest(data, True, "0.0.1")[0]
    (small / "manifest.json").write_bytes(data)
    (small / "manifest.sig").write_bytes(signature)
    TEMPLATE.write_bytes(data)
    (big / "SHA256SUMS.txt").write_text("".join(f"{_sha(big / n)}  {n}\n" for n in (SETUP, ZIP, SOURCE)), encoding="ascii")
    print(f"\nGitHub etiketi: {TAG}\n  Releases bolumune: {big}\n  pdfpratik klasorune: {small}")


if __name__ == "__main__":
    try:
        {"anahtar": keys, "tasinabilir": portable, "yayin": release}[sys.argv[1]]()
    except anahtar.KeyProblem as exc:
        raise SystemExit(f"DURDURULDU: {exc}")
