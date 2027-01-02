"""İndirilen güncellemeyi yerleştirir.

Kurulu sürüm: imzası ve özeti doğrulanmış kurulum programı çalışır, bitince PDFPratik yeniden açılır.
Taşınabilir sürüm: yeni program geçici klasöre açılır, eski kapanınca dosyaların yerini kendisi değiştirir.
Bir aksilik olursa eski sürüm yerine geri konur. `Veriler` klasörüne dokunulmaz.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from core.config import EDITION_FILE, EXE_DIR
from core.lang import T_

EXE = "PDFPratik.exe"
FLAG = "--yerlestir"
PARTS = (EXE, "_internal", EDITION_FILE)
OLD = ".eski"
WAIT = 30  # saniye


class PlaceError(Exception):
    pass


def writable(folder: Path) -> bool:
    probe = folder / ".pdfpratik_yazma"
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def _run(*command) -> None:
    flags = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {}  # bu program kapanınca da sürsün
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # açılan program kendi dosyalarını kullansın
    subprocess.Popen([str(c) for c in command], close_fds=True, cwd=str(Path(command[0]).parent), env=env, **flags)


def for_everyone(folder: Path = EXE_DIR) -> bool:
    """Program, Program Files'a mı kurulmuş?"""
    places = {os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")} - {None, ""}
    return any(Path(p) in folder.parents for p in places)


def run_setup(path: Path) -> None:
    """Kurulum yalnızca ilerleme çubuğu gösterir, bitince programı açar. Herkes için kurulmuşsa Windows izin sorar."""
    _run(path, "/ALLUSERS" if for_everyone() else "/CURRENTUSER", "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS")


def unpack(archive: Path) -> Path:
    """Taşınabilir paketi yanındaki klasöre açar ve programın klasörünü döndürür."""
    out = archive.with_suffix("")
    shutil.rmtree(out, ignore_errors=True)
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name:
                raise PlaceError(T_("Paketin içinde beklenmeyen bir dosya yolu var."))
        z.extractall(out)
    root = out / "PDFPratik"
    if not all((root / p).exists() for p in PARTS):
        raise PlaceError(T_("İndirilen pakette eksik dosya var."))
    return root


def start_swap(new: Path, target: Path = EXE_DIR) -> None:
    _run(new / EXE, FLAG, target)


def _patiently(work) -> None:
    """Eski program dosyaları bırakana kadar bekler."""
    end = time.monotonic() + WAIT
    while True:
        try:
            return work()
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.3)


def _remove(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)


def clean(target: Path = EXE_DIR) -> None:
    """Yerini yenisine bırakmış eski dosyaları siler."""
    for name in PARTS:
        try:
            _remove(target / (name + OLD))
        except OSError:
            pass  # hâlâ kullanılıyorsa bir sonraki açılışta silinir


def swap(new: Path, target: Path) -> None:
    """`target` içindeki programı `new` ile değiştirir. Olmazsa eskisini geri koyar ve PlaceError verir."""
    moved, placed = [], []
    clean(target)
    try:
        for name in PARTS:
            if (target / name).exists():
                _patiently(lambda n=name: os.replace(target / n, target / (n + OLD)))
                moved.append(name)
        for name in PARTS:
            placed.append(name)
            source = new / name
            shutil.copytree(source, target / name) if source.is_dir() else shutil.copy2(source, target / name)
    except OSError as exc:
        for name in placed:
            _remove(target / name)
        for name in moved:
            os.replace(target / (name + OLD), target / name)
        raise PlaceError(T_("Yeni sürüm yerleştirilemedi, eskisi geri kondu: {0}").format(exc)) from exc


def main(target: str) -> int:
    """`PDFPratik.exe --yerlestir <klasör>`: yeni programın ilk işi."""
    place, new = Path(target), Path(sys.executable).resolve().parent
    if not (place / EXE).exists() or place.resolve() == new:
        return 1
    code = 0
    try:
        swap(new, place)
    except PlaceError:
        code = 1
    _run(place / EXE)
    return code
