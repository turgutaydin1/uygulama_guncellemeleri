"""İmzalı güncelleme: önce Ed25519 imzası, sonra sürüm bilgisi, en son dosyanın SHA-256 özeti denetlenir.

Belgeler hiçbir yere gönderilmez; yalnızca iki küçük dosya okunur. Programda ağa çıkan tek yer burasıdır.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

from PySide6.QtCore import QThread, Signal

from core import settings, support
from core.config import (PORTABLE, UPDATE_DOWNLOADS, UPDATE_MANIFEST_URL, UPDATE_PUBLIC_KEY_B64, UPDATE_SIGNATURE_URL,
                         UPDATES_ON, data_dir)
from core.version import APP_NAME, APP_VERSION
from core.lang import T_

HEADERS = {"User-Agent": APP_NAME, "Cache-Control": "no-cache"}
TIMEOUT = 10
HOSTS = {"raw.githubusercontent.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
MAX_TEXT = 200_000
MAX_FILE = 600_000_000


class Untrusted(ValueError):
    """İmza, adres veya özet tutmadı: güncelleme yapılmaz."""

    def __init__(self, message: str, alarming: bool = False):
        super().__init__(message)
        self.alarming = alarming  # kullanıcıya ayrı bir uyarı penceresiyle gösterilecek kadar ciddi


@dataclass(frozen=True)
class Release:
    version: str
    changelog: tuple[str, ...] = ()
    url: str = ""
    sha256: str = ""
    date: str = ""            # GG.AA.YYYY
    important: bool = False   # zorunlu veya artık desteklenmeyen sürümden geçiş

    @property
    def name(self) -> str:
        return self.url.rsplit("/", 1)[-1]


def trusted(url: str) -> bool:
    try:
        parts = urlparse(url)
        return parts.scheme == "https" and parts.hostname in HOSTS and parts.port in (None, 443) and not parts.username
    except ValueError:
        return False


def folder() -> Path:
    return data_dir() / "guncelleme"


def verify(manifest: bytes, signature: bytes, key: str) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key, validate=True)).verify(
            base64.b64decode(signature.strip(), validate=True), manifest)
    except (InvalidSignature, ValueError) as exc:
        raise Untrusted(T_("Güncelleme bilgisinin imzası doğrulanamadı. Güvenliğin için güncelleme yapılmadı. Yeni sürüm şu an yükleniyor olabilir, biraz sonra tekrar dene.")) from exc


def _time(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def read_manifest(data: bytes, portable: bool = PORTABLE, current: str = APP_VERSION,
                  seen: str = "") -> tuple[Release | None, str]:
    """İmzası doğrulanmış bilgiden yeni sürümü çıkarır. Dönen ikinci değer bilginin tarihidir."""
    from packaging.version import Version

    root = json.loads(data.decode("utf-8"))
    if root.get("app") != APP_NAME or root.get("schema_version") != 1:
        raise Untrusted(T_("Güncelleme bilgisi bu programa ait değil."))
    stamp = str(root["updated_at"])
    when = _time(stamp)
    if seen and when < _time(seen):
        raise Untrusted(T_("Sunucudaki güncelleme bilgisi daha önce görülenden eski. Güvenliğin için kullanılmadı."))
    block = root["platforms"]["windows"]
    latest, now = Version(str(block["latest_version"])), Version(current)
    if latest <= now:
        return None, stamp
    kind = "portable_" if portable else ""
    url, digest = str(block.get(kind + "download_url") or ""), str(block.get(kind + "sha256") or "").lower()
    if not url.startswith(UPDATE_DOWNLOADS) or ".." in url or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise Untrusted(T_("Yeni sürümün adresi veya özeti geçersiz. Güvenliğin için indirilmedi."))
    important = bool(block.get("force_update")) or now < Version(str(block.get("min_supported_version") or "0"))
    return Release(str(latest), tuple(str(x) for x in block.get("changelog", ())), url, digest,
                   when.strftime("%d.%m.%Y"), important), stamp


def _get(url: str, **options):
    """Yalnızca HTTPS ve bilinen GitHub adresleri. Her yönlendirme, gidilmeden önce denetlenir."""
    import requests

    for _ in range(6):
        if not trusted(url):
            raise Untrusted(T_("Güncelleme sunucusu beklenmeyen bir adrese yönlendirdi. Güvenliğin için durduruldu."))
        reply = requests.get(url, timeout=TIMEOUT, headers=HEADERS, verify=True, allow_redirects=False, **options)
        if reply.status_code not in (301, 302, 303, 307, 308):
            return reply
        url = urljoin(url, reply.headers.get("Location", ""))
    raise Untrusted(T_("Güncelleme sunucusu çok fazla yönlendirme yaptı."))


def sweep() -> None:
    """Önceki güncellemeden kalan dosyaları siler."""
    shutil.rmtree(folder(), ignore_errors=True)


def intact(path: Path, release: Release) -> bool:
    """Dosya, çalıştırılmadan hemen önce bir kez daha denetlenir."""
    try:
        with open(path, "rb") as f:
            return hmac.compare_digest(hashlib.file_digest(f, "sha256").hexdigest(), release.sha256)
    except OSError:
        return False


class UpdateCheck(QThread):
    result = Signal(str, object)  # mesaj, yeni sürüm (yoksa None)

    def run(self) -> None:
        import requests

        if not UPDATES_ON:
            self.result.emit(T_("Bu sürümde güncelleme kapalı."), None)
            return
        try:
            files = []
            for url in (UPDATE_MANIFEST_URL, UPDATE_SIGNATURE_URL):
                reply = _get(url)
                if reply.status_code == 404:
                    if files:
                        raise Untrusted(T_("Güncelleme bilgisi imzasız. Güvenliğin için güncelleme yapılmadı."))
                    self.result.emit(T_("Henüz yayınlanmış bir sürüm yok."), None)
                    return
                reply.raise_for_status()
                if len(reply.content) > MAX_TEXT:
                    raise Untrusted(T_("Güncelleme bilgisi beklenenden büyük, kullanılmadı."))
                files.append(reply.content)
            verify(*files, UPDATE_PUBLIC_KEY_B64)
            release, stamp = read_manifest(files[0], seen=settings.update_seen())
            settings.set_update_seen(stamp)
            fresh = json.loads(files[0]).get("support_url")  # isteğe bağlı; yalnızca imzası doğrulanmış bilgiden
            settings.set_support_url(fresh if support.valid(fresh) else "")
            self.result.emit(T_("Yeni sürüm var: {0}").format(release.version) if release else
                             T_("En güncel sürümü kullanıyorsun ({0}).").format(APP_VERSION), release)
        except requests.RequestException:
            self.result.emit(T_("Bağlantı kurulamadı. İnternetini kontrol edip tekrar dene."), None)
        except Untrusted as exc:
            self.result.emit(str(exc), None)
        except Exception:
            self.result.emit(T_("Güncelleme bilgisi okunamadı."), None)


class UpdateDownload(QThread):
    progress = Signal(int)
    done = Signal(str)      # doğrulanmış dosya
    failed = Signal(str, bool)  # mesaj, ayrıca uyarı penceresi gösterilsin mi

    def __init__(self, release: Release, parent=None):
        super().__init__(parent)
        self.release = release

    def run(self) -> None:
        import requests

        try:
            sweep()
            folder().mkdir(parents=True, exist_ok=True)
            path = folder() / re.sub(r"[^\w.-]", "_", self.release.name)
            digest, got = hashlib.sha256(), 0
            with _get(self.release.url, stream=True) as reply:
                reply.raise_for_status()
                total = int(reply.headers.get("Content-Length") or 0)
                with open(path, "wb") as out:
                    for chunk in reply.iter_content(1 << 16):
                        if self.isInterruptionRequested():
                            raise InterruptedError
                        got += len(chunk)
                        if got > MAX_FILE:
                            raise Untrusted(T_("İndirilen dosya beklenenden çok büyük, durduruldu."))
                        out.write(chunk)
                        digest.update(chunk)
                        if total:
                            self.progress.emit(min(100, got * 100 // total))
            if not hmac.compare_digest(digest.hexdigest(), self.release.sha256):
                raise Untrusted(T_("GÜVENLİK UYARISI: İndirilen dosya yayınlanan dosyayla aynı değil. Bozulmuş veya değiştirilmiş olabilir. Dosya silindi, güncelleme yapılmadı."), alarming=True)
            self.done.emit(str(path))
        except InterruptedError:
            self._stop(T_("İndirme iptal edildi."))
        except Untrusted as exc:
            self._stop(str(exc), exc.alarming)
        except (requests.RequestException, OSError):
            self._stop(T_("Güncelleme indirilemedi. İnternetini ve diskteki boş yeri kontrol edip tekrar dene."))

    def _stop(self, message: str, alarming: bool = False) -> None:
        sweep()
        self.failed.emit(message, alarming)
