import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
ASSETS_DIR = APP_DIR / "assets"
ICONS_DIR = ASSETS_DIR / "icons"
SVG_ICONS_DIR = ICONS_DIR / "svg"
STYLES_DIR = ASSETS_DIR / "styles"
LICENSES_DIR = ASSETS_DIR / "licenses"

CONTACT_EMAIL = "turgutaydin1@gmail.com"
# Geliştirmeyi Destekle: açmak için SUPPORT_ON = True yeter, gerisi hazır durur.
SUPPORT_ON = False
# Penceredeki sayfa. İmzalı güncelleme bilgisindeki "support_url" bunun önüne geçebilir.
SUPPORT_URL = "https://buymeacoffee.com/turgutaydin1"

# Sürüm türü: exe'nin yanındaki dosyada yazar. Dosya yoksa normal kurulumdur.
EXE_DIR = Path(sys.executable).resolve().parent
EDITION_FILE = "surum_turu.txt"


def _edition() -> str:
    try:
        text = (EXE_DIR / EDITION_FILE).read_text(encoding="ascii").strip() if FROZEN else ""
    except (OSError, ValueError):
        text = ""
    return text if text in ("tasinabilir", "magaza") else "kurulu"


EDITION = _edition()
PORTABLE = EDITION == "tasinabilir"
# Sağ tık menüsü yalnızca klasik kurulumda kayıt defterine yazılır. Taşınabilir sürüm kayıt defterine
# hiç dokunmaz; Mağaza (MSIX) sürümünde dosya türü ilişkisi paket tanımından (AppxManifest) gelir, bu
# yüzden çalışma anında HKCU'ya yazılmaz (MSIX bu kayıtları Windows'tan gizler). Orada menüyü paketteki
# küçük kitaplık verir: kurulum/magaza/sagtik.
SHELL_MENU_OK = EDITION == "kurulu"

# Güncelleme: küçük, imzalı sürüm bilgisi bu klasörden okunur; büyük dosyalar aynı deponun Releases bölümündedir.
UPDATE_REPO = "turgutaydin1/uygulama_guncellemeleri"
UPDATE_BASE = f"https://raw.githubusercontent.com/{UPDATE_REPO}/main/pdfpratik/"
UPDATE_MANIFEST_URL = UPDATE_BASE + "manifest.json"
UPDATE_SIGNATURE_URL = UPDATE_BASE + "manifest.sig"
UPDATE_DOWNLOADS = f"https://github.com/{UPDATE_REPO}/releases/download/"
UPDATE_KEY_FILE = ASSETS_DIR / "guncelleme_anahtari.pub"  # yalnızca genel anahtar; gizli olanı hiçbir zaman burada değildir


def _public_key() -> str:
    try:
        return UPDATE_KEY_FILE.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""


UPDATE_PUBLIC_KEY_B64 = _public_key()
# Anahtar yoksa imza denetlenemez, güncelleme hiç çalışmaz. Microsoft Store sürümünü Store günceller.
UPDATES_ON = bool(UPDATE_PUBLIC_KEY_B64) and EDITION != "magaza"

# Lisans (AGPL-3.0) gereği programın kaynak kodu herkese açıktır.
SOURCE_URL = "https://github.com/turgutaydin1/uygulama_guncellemeleri/tree/main/pdfpratik/kaynak"

DEFAULT_THEME = "light"


def data_dir() -> Path:
    """İmzalar, kurtarma kopyaları ve indirilen güncellemeler. Taşınabilir sürümde programın yanındadır."""
    if PORTABLE:
        root = EXE_DIR / "Veriler"
        try:
            root.mkdir(exist_ok=True)
            if os.access(root, os.W_OK):
                return root
        except OSError:
            pass  # salt okunur yer (ör. yazmaya kapalı USB): bilgisayardaki klasör kullanılır
    from PySide6.QtCore import QStandardPaths
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
