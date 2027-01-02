"""Ağır işleri ayrı bir işlemde çalıştırır.

MuPDF resim sıkıştırırken ve metin tanırken Python'u kilitler; aynı işlemde yapılsa pencere donar.
Bu dosya hem ana programın çağırdığı `run` işlevini hem de yardımcı işlemin kendisini içerir.
Yardımcı işlemde PySide yüklenmez, böylece hızlı açılır.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable
from core.lang import T_

FLAG = "--yardimci"


class HelperError(Exception):
    pass


def run(job: dict, data: bytes, secret: str = "", stopped: Callable[[], bool] = lambda: False,
        progress: Callable[[int], None] | None = None) -> tuple[dict, bytes]:
    """İşi yapar, (sonuç, baytlar) döndürür. `stopped` True olursa işlem kapatılır, InterruptedError yükselir."""
    if getattr(sys, "frozen", False):
        command = [sys.executable, FLAG]
    else:
        command = [sys.executable, str(Path(__file__).resolve().parent.parent / "main.py"), FLAG]
    flags = {}
    if sys.platform == "win32":
        flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    with tempfile.TemporaryDirectory(prefix="pdfpratik_", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        (folder / "is.json").write_text(json.dumps(job), encoding="utf-8")
        (folder / "girdi").write_bytes(data)
        process = subprocess.Popen([*command, name], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, **flags)
        try:
            process.stdin.write(secret.encode("utf-8"))  # şifre komut satırında görünmesin
            process.stdin.close()
            while process.poll() is None:
                if stopped():
                    raise InterruptedError
                if progress:
                    try:
                        progress((folder / "ilerleme").stat().st_size)  # yüzde kadar bayt yazılır
                    except OSError:
                        pass
                time.sleep(0.03)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
        try:
            answer = json.loads((folder / "sonuc.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HelperError(T_("Yardımcı işlem beklenmedik biçimde kapandı.")) from exc
        if "hata" in answer:
            raise HelperError(answer["hata"])
        output = folder / "cikti"
        return answer, output.read_bytes() if output.exists() else b""


# ------------------------------------------------------------------ yardımcı işlem

def _compress(job: dict, data: bytes, password: str) -> tuple[dict, bytes]:
    from core.shrink import contents, shrink

    with open(Path(job["klasor"]) / "ilerleme", "ab", buffering=0) as track:
        def step(percent: int) -> None:
            track.write(b"." * (percent - track.tell()))
        out, changed = shrink(data, password, job["dpi"], job["quality"], job["protected"], step)
    return {"changed": changed, "contents": contents(out, password)}, out


def _ocr(job: dict, data: bytes, _: str) -> tuple[dict, bytes]:
    import pymupdf

    pix = pymupdf.Pixmap(data)
    pix.set_dpi(job["dpi"], job["dpi"])
    # Gri resimde pdfocr_tobytes hata vermeden boş döner; ana program RGB gönderir.
    read = pymupdf.open(stream=pix.pdfocr_tobytes(compress=False, language="tur", tessdata=job["tessdata"]),
                        filetype="pdf")
    page = read[0]
    words, lines = [], [line for block in page.get_text("rawdict", flags=0)["blocks"] for line in block.get("lines", ())]
    for n, line in enumerate(lines):
        for span in line["spans"]:
            piece = []
            for c in [*span["chars"], None]:
                if c is not None and not c["c"].isspace():
                    piece.append(c)
                elif piece:
                    x = piece[0]["bbox"][0]
                    words.append((x, span["origin"][1] if "origin" in span else piece[0]["origin"][1], piece[-1]["bbox"][2] - x,
                                  "".join(p["c"] for p in piece), min(span["bbox"][1], line["bbox"][1]), n))
                    piece = []
    return {"words": words, "size": [page.rect.width, page.rect.height]}, b""


def worker(folder: str) -> int:
    root = Path(folder)
    if hasattr(os, "nice"):  # Windows'ta aynı işi BELOW_NORMAL_PRIORITY_CLASS görür
        os.nice(8)
    try:
        secret = sys.stdin.buffer.read().decode("utf-8") if sys.stdin else ""
        job = json.loads((root / "is.json").read_text(encoding="utf-8"))
        job["klasor"] = folder
        answer, output = {"compress": _compress, "ocr": _ocr}[job["op"]](job, (root / "girdi").read_bytes(), secret)
        if output:
            (root / "cikti").write_bytes(output)
    except Exception as exc:
        answer = {"hata": f"{type(exc).__name__}: {exc}"}
    (root / "sonuc.json").write_text(json.dumps(answer), encoding="utf-8")
    return 0
