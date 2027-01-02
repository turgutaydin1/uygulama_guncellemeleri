"""Microsoft Store (MSIX) paketi hazirlar. Store surumu: guncelleyici kapali; sag tik menusunu paket tanitir.

    python tools/magaza.py varliklar     tile / logo PNG'lerini uretir (kurulum/magaza/Assets)
    python tools/magaza.py paket         cikti/PDFPratik klasorunden imzasiz .msix yapar (Store'a yuklenir)
    python tools/magaza.py test-imzala   yerelde denemek icin kendinden imzali .msix yapar (Store'a YUKLENMEZ)

Once `kurulum_yap.bat` (PyInstaller) calisip cikti/PDFPratik klasorunu uretmis olmali.
Store kimlik degerleri kurulum/magaza/kimlik.json icindedir; Partner Center'dan alinir.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.config import EDITION_FILE  # noqa: E402
from core.version import APP_VERSION  # noqa: E402

BUILT = ROOT / "cikti" / "PDFPratik"          # PyInstaller ciktisi (exe + _internal)
MAGAZA = ROOT / "kurulum" / "magaza"
ASSETS = MAGAZA / "Assets"
MANIFEST_TPL = MAGAZA / "AppxManifest.xml"
MENU_DLL = MAGAZA / "sagtik" / "pdfpratik_sagtik.dll"   # tools/sagtik_derle.py
KIMLIK = MAGAZA / "kimlik.json"
ICON = ROOT / "assets" / "icons" / "pdfpratik_icon.png"   # 1024x1024 seffaf
STAGE = ROOT / "cikti" / "msix"
OUT = ROOT / "cikti" / f"PDFPratik_Store_{APP_VERSION}.msix"
OUT_TEST = ROOT / "cikti" / f"PDFPratik_Store_Test_{APP_VERSION}.msix"
BG = (15, 23, 42, 255)   # #0F172A, tile arka plani (yalniz flatten gereken yerde)

# ad: (genislik, yukseklik, ikonun kaplama orani, seffaf mi)
TILES = {
    "Square44x44Logo.png": (44, 44, 0.90, True),
    "Square71x71Logo.png": (71, 71, 0.66, True),
    "Square150x150Logo.png": (150, 150, 0.66, True),
    "Square310x310Logo.png": (310, 310, 0.60, True),
    "Wide310x150Logo.png": (310, 150, 0.60, True),      # oran yukseklige gore
    "StoreLogo.png": (50, 50, 0.90, True),
    "SplashScreen.png": (620, 300, 0.45, True),         # oran yukseklige gore
}
# Gorev cubugu icin net ikon boyutlari (plakasiz, seffaf)
UNPLATED = [16, 24, 32, 48, 256]


def _place(icon: Image.Image, w: int, h: int, frac: float) -> Image.Image:
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    side = max(1, int(min(w, h) * frac))
    scaled = icon.resize((side, side), Image.LANCZOS)
    canvas.alpha_composite(scaled, ((w - side) // 2, (h - side) // 2))
    return canvas


def varliklar() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = Image.open(ICON).convert("RGBA")
    for name, (w, h, frac, _clear) in TILES.items():
        _place(icon, w, h, frac).save(ASSETS / name)
    for size in UNPLATED:
        frac = 0.95 if size >= 32 else 1.0
        _place(icon, size, size, frac).save(ASSETS / f"Square44x44Logo.targetsize-{size}_altform-unplated.png")
    print(f"  {len(TILES) + len(UNPLATED)} gorsel uretildi -> {ASSETS}")


# Windows SDK kurulu degilse Microsoft'un resmi paketinden yalnizca gereken araclar alinir (22 MB).
KIT = ROOT / ".venv" / "paket_araci"
KIT_URL = ("https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.buildtools/10.0.28000.3231/"
           "microsoft.windows.sdk.buildtools.10.0.28000.3231.nupkg")
KIT_SHA256 = "8a4264ae5b6294fbe74718f954fe276a5ee88c0df2b2483a6e5f53ce2be963d0"


def arac() -> None:
    """Paketleme aracini indirir, parmak izini dogrular, .venv/paket_araci klasorune acar."""
    import hashlib
    import io
    import urllib.request
    import zipfile
    print("  Microsoft'un paketleme araci indiriliyor (22 MB)...")
    with urllib.request.urlopen(KIT_URL, timeout=60) as reply:
        data = reply.read()
    if hashlib.sha256(data).hexdigest() != KIT_SHA256:
        raise SystemExit("DURDURULDU: inen dosya beklenenden farkli, kullanilmadi.")
    shutil.rmtree(KIT, ignore_errors=True)
    KIT.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            parts = name.split("/")
            if len(parts) == 4 and parts[0] == "bin" and parts[2] == "x64":
                (KIT / parts[3]).write_bytes(z.read(name))


def _tools() -> tuple[Path, Path]:
    """Windows SDK'daki makeappx.exe ve signtool.exe (en yuksek surum)."""
    if (KIT / "makeappx.exe").exists():
        return KIT / "makeappx.exe", KIT / "signtool.exe"
    bins = sorted((Path(r"C:\Program Files (x86)\Windows Kits\10\bin").glob("10.*/x64")),
                  key=lambda p: [int(x) for x in p.parent.name.split(".")])
    for base in reversed(bins):
        mk, sg = base / "makeappx.exe", base / "signtool.exe"
        if mk.exists() and sg.exists():
            return mk, sg
    arac()
    return KIT / "makeappx.exe", KIT / "signtool.exe"


def menu_types() -> str:
    """Sag tik menusunun cikacagi dosya turleri (core/shell.py ile ayni)."""
    from core.shell import MENUS
    return "\n".join(f'''            <desktop5:ItemType Type="{ext}">
              <desktop5:Verb Id="PDFPratik" Clsid="7c0b6b52-3c1e-4b57-9a0e-5d1f0c7a4e21" />
            </desktop5:ItemType>''' for kinds in MENUS for ext in kinds)


def menu_texts() -> str:
    """Menudeki yazilar butun dillerde: dil <sekme> islem <sekme> yazi."""
    from core.lang import LANG_DIR, LANGUAGES
    from core.shell import ACTIONS
    rows = []
    for language in LANGUAGES:
        path = LANG_DIR / f"{language.code}.json"
        table = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        rows += [f"{language.code}\t{key}\t{table.get(text, text)}" for key, text in ACTIONS.items()]
    return "\n".join(rows) + "\n"


def _built_version() -> str:
    """cikti/PDFPratik klasorundeki programin surumu: yayin.py'nin yazdigi bilgiden okunur."""
    found = sorted((ROOT / "cikti" / "GitHub" / "1_Releases").glob("PDFPratik_Kurulum_*.exe"))
    return found[-1].stem.rsplit("_", 1)[-1] if found else ""


def _manifest(publisher: str, identity_name: str, display_name: str) -> str:
    ver = ".".join((APP_VERSION.split(".") + ["0", "0", "0"])[:3]) + ".0"  # Store: 4 parca, son hane 0
    text = MANIFEST_TPL.read_text(encoding="utf-8")
    for token, value in (("@IDENTITY_NAME@", identity_name), ("@PUBLISHER@", publisher),
                         ("@VERSION@", ver), ("@MENU_TYPES@", menu_types()), ("@PUBLISHER_DISPLAY_NAME@", display_name)):
        text = text.replace(token, value)
    return text


def _prune(stage: Path) -> None:
    """MSIX'te '[Content_Types].xml' ve '_rels' adlari rezervedir. python-docx calisirken
    yalnizca default.docx (zip) kullanir; acilmis default-docx-template klasoru gereksiz ve
    bu rezerve adlari icerdigi icin paketlemeyi bozar. Cikarilir."""
    removed = 0
    for path in list(stage.rglob("default-docx-template")):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
    for path in list(stage.rglob("*")):  # guvenlik agi: rezerve adli baska dosya kalmasin
        if path.is_file() and path.name.lower() == "[content_types].xml":
            path.unlink()
            removed += 1
    if removed:
        print(f"  MSIX'e uymayan {removed} oge paketten cikarildi (docx sablonu).")


def _stage(publisher: str, identity_name: str, display_name: str) -> None:
    if not (BUILT / "PDFPratik.exe").exists():
        raise SystemExit("DURDURULDU: once kurulum_yap.bat calistir (cikti/PDFPratik yok).")
    if not ASSETS.exists():
        varliklar()
    shutil.rmtree(STAGE, ignore_errors=True)
    shutil.copytree(BUILT, STAGE)
    _prune(STAGE)
    shutil.copytree(ASSETS, STAGE / "Assets")
    (STAGE / EDITION_FILE).write_text("magaza", encoding="ascii")   # surum_turu.txt: Store surumu
    shutil.copy2(MENU_DLL, STAGE / MENU_DLL.name)
    (STAGE / "sagtik.txt").write_bytes(menu_texts().encode("utf-8"))
    (STAGE / "AppxManifest.xml").write_text(_manifest(publisher, identity_name, display_name), encoding="utf-8")


def _pack(out: Path) -> None:
    mk, _ = _tools()
    out.unlink(missing_ok=True)
    subprocess.run([str(mk), "pack", "/d", str(STAGE), "/p", str(out), "/o"], check=True)
    print(f"\n  Paket: {out}  ({out.stat().st_size // 1_000_000} MB)")


def paket() -> None:
    k = json.loads(KIMLIK.read_text(encoding="utf-8"))
    if "PLACEHOLDER" in k["identity_name"] or "PLACEHOLDER" in k["publisher"]:
        raise SystemExit("DURDURULDU: Microsoft'un verdigi kimlik henuz girilmemis (kurulum/magaza/kimlik.json).")
    built = _built_version()
    if built != APP_VERSION:
        raise SystemExit(f"DURDURULDU: cikti klasorundeki program {built or 'eski'}, kod {APP_VERSION}. Once kurulum_yap.bat calistir.")
    _stage(k["publisher"], k["identity_name"], k["publisher_display_name"])
    _pack(OUT)
    print("  Bu dosya Partner Center'a IMZASIZ yuklenir; Store kendi sertifikasiyla imzalar.")


def test_imzala() -> None:
    """Yerelde kurup denemek icin: kendinden imzali sertifika + o yayimciyla paket. Store'a yuklenmez."""
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    subject = "CN=PDFPratik-Test"
    cert_dir = ROOT / "cikti"
    pfx = cert_dir / "pdfpratik_test.pfx"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PDFPratik-Test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.ObjectIdentifier("1.3.6.1.5.5.7.3.3")]), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    from cryptography.hazmat.primitives.serialization import pkcs12, BestAvailableEncryption
    pfx.write_bytes(pkcs12.serialize_key_and_certificates(b"PDFPratik", key, cert, None,
                                                          BestAvailableEncryption(b"test")))
    _stage(subject, "PDFPratik.Test", "PDFPratik Test")
    _pack(OUT_TEST)
    _, sg = _tools()
    subprocess.run([str(sg), "sign", "/fd", "SHA256", "/a", "/f", str(pfx), "/p", "test", str(OUT_TEST)], check=True)
    print(f"\n  Test paketi imzalandi: {OUT_TEST}")
    print("  Yerelde kurmak icin once sertifikayi 'Guvenilen Kok' deposuna ekle:")
    print(f"    Import-PfxCertificate -FilePath \"{pfx}\" -CertStoreLocation Cert:\\LocalMachine\\Root -Password (ConvertTo-SecureString 'test' -AsPlainText -Force)")
    print(f"  Sonra: Add-AppxPackage \"{OUT_TEST}\"")


if __name__ == "__main__":
    try:
        {"varliklar": varliklar, "paket": paket, "test-imzala": test_imzala}[sys.argv[1]]()
    except (KeyError, IndexError):
        raise SystemExit(__doc__)
